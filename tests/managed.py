import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import httpx
import psycopg
import pyotp
import pytest

from common.files import private
from deploy.company import SetupError
from deploy.company.database import install, ready
from deploy.company.layout import create
from deploy.localdb import invoke
from server.app import factory
from tests.deployment_fixture import fixture
from tests.live import serve
from tests.maintenance import historical, key_checks
from tests.operations import close, rotate
from tests.test_company import DEMO


def connection(port):
    return {"host": "127.0.0.1", "port": port}


def provision(base, env, password):
    with psycopg.connect(
        host=env["PGHOST"], port=env["PGPORT"], dbname="postgres", autocommit=True
    ) as db:
        secret = db.pgconn.encrypt_password(password, b"nd_owner", b"scram-sha-256").decode()
        db.execute(
            psycopg.sql.SQL("CREATE ROLE nd_owner NOCREATEROLE LOGIN PASSWORD {}").format(
                psycopg.sql.Literal(secret)
            )
        )
        db.execute("CREATE DATABASE netdoctor OWNER nd_owner")
        db.execute("CREATE DATABASE netdoctor_legacy OWNER nd_owner")
    private(base / "owner-password", password)


def role_creation(base, env, allowed):
    assert Path(env["PGHOST"]) == base
    with (
        patch.dict(os.environ, {"PGHOST": str(base), "PGPORT": env["PGPORT"]}, clear=True),
        psycopg.connect(dbname="postgres", autocommit=True) as db,
    ):
        if allowed:
            db.execute("ALTER ROLE nd_owner CREATEROLE")
        else:
            db.execute("ALTER ROLE nd_owner NOCREATEROLE")
        assert db.execute(
            "SELECT rolcreaterole FROM pg_roles WHERE rolname='nd_owner'"
        ).fetchone() == (allowed,)


def configure(root, env):
    files = root / "cabinet" / "secrets"
    active = {k: v for k, v in env.items() if not k.startswith("ND_")}
    active.update(
        ND_ENV="staging",
        ND_REQUIRE_BINDING="1",
        ND_SITE_FILE=str(files / "site.json"),
        ND_PARTNERS_FILE=str(files / "partners"),
        ND_VAULT_FILE=str(files / "vault"),
        ND_METRICS_FILE=str(files / "metrics"),
    )
    for name in ("api", "worker"):
        value = (files / (name + "-db")).read_text().replace("/run/secrets/ca", str(files / "ca"))
        private(root / (name + "-dsn"), value.encode())
    with patch.dict(
        os.environ, {**active, "ND_DATABASE_URL_FILE": str(root / "api-dsn")}, clear=True
    ):
        app = factory()
        with (
            serve(app, 0) as port,
            httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as http,
        ):
            assert http.get("/health/ready").is_success
            assert http.get("/install/company.json").json()["profile"] is None
            invite = json.loads((root / "first-entry.json").read_bytes())
            assert invite["login"] == "owner"
            previous = json.loads((root / "original").read_bytes())
            assert (
                http.post(
                    "/api/v1/enrollments/begin",
                    json={"organization": "north", "code": previous["code"]},
                ).status_code
                == 410
            )
            entry = (
                http.post(
                    "/api/v1/enrollments/begin",
                    json={"organization": "north", "code": invite["code"]},
                )
                .raise_for_status()
                .json()
            )
            if time.time() % 30 > 28:
                time.sleep(2.1)
            body = {
                "organization": "north",
                "credential": entry["credential"],
                "otp": pyotp.TOTP(entry["factor"]).now(),
            }
            account = http.post("/api/v1/enrollments/activate", json=body).raise_for_status().json()
            assert account["role"] == "admin"
            http.headers["Authorization"] = "Bearer " + account["token"]
            http.put("/api/v1/company", json={"revision": 0, "profile": DEMO}).raise_for_status()
            assert http.get("/install/company.json").raise_for_status().json()["profile"] == DEMO
            rotate(root, http, entry)
        subprocess.run(
            [sys.executable, "-m", "server.worker", "--once"],
            check=True,
            env={**active, "ND_DATABASE_URL_FILE": str(root / "worker-dsn")},
            timeout=30,
        )


def run(base, env, port, config, materials, root):
    password = secrets.token_urlsafe(36).encode()
    provision(base, env, password)
    create(config, materials, root)
    env = {**env, "PGHOSTADDR": "127.0.0.1"}
    with patch.dict(os.environ, env, clear=True):
        try:
            install(root, base / "owner-password", "south")
        except ValueError:
            pass
        else:
            raise AssertionError("Смена компании прошла без подтверждения")
        assert not (root / "first-entry.json").exists()
        with pytest.raises(SetupError, match="CREATEROLE"):
            install(root, base / "owner-password", "north")
        assert not (root / "first-entry.json").exists()
        role_creation(base, env, True)
        applied = install(root, base / "owner-password", "north")
        assert applied[-1].endswith(".sql")
        assert ready(root) == {"api": "nd_api", "worker": "nd_delivery"}
        invite = root / "first-entry.json"
        saved = invite.read_bytes()
        invite.rename(base / "saved")
        try:
            install(root, base / "owner-password", "north")
        except ValueError as error:
            assert "пустой" in str(error)
        else:
            raise AssertionError("Принята непустая схема")
        assert not invite.exists()
        (base / "saved").rename(invite)
        assert invite.read_bytes() == saved
        try:
            with patch.dict(os.environ, {"PGHOSTADDR": "127.0.0.1"}):
                psycopg.connect(
                    **connection(port),
                    user="nd_owner",
                    password=password.decode(),
                    dbname="netdoctor",
                    sslmode="verify-full",
                    sslrootcert=str(materials / "db-ca.pem"),
                )
        except psycopg.OperationalError:
            pass
        else:
            raise AssertionError("Принят сертификат чужого домена")
        role_creation(base, env, False)
        assert ready(root) == {"api": "nd_api", "worker": "nd_delivery"}
        key_checks(root)
        configure(root, env)
        historical(config, materials, root)
        close(root)
        print(
            json.dumps(
                {
                    "postgreSQL_TLS": True,
                    "wrong_host_rejected": True,
                    "createrole_only_for_provisioning": True,
                    "migrations": len(applied),
                    "service_accounts": 2,
                    "repeat_rejected": True,
                    "admin_otp": True,
                    "wrong_vault_rejected": True,
                    "schema_upgrade": "011",
                    "migration_rollback": True,
                    "idempotent_upgrade": True,
                    "company_profile": True,
                    "worker": True,
                    "owner_rotation": True,
                    "final_export_verified": True,
                    "retirement_checked": True,
                }
            )
        )


def main():
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="nd-managed-") as work:
        base = Path(work)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        config, materials, root = fixture(base, port)
        data = base / "data"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PG", "ND_"))}
        env.update(PGHOST=str(base), PGPORT=str(port), PGTZ="UTC")
        invoke(
            env,
            "initdb",
            "-D",
            data,
            "--auth-local=peer",
            "--auth-host=reject",
            "--encoding=UTF8",
            "--locale=C",
        )
        (data / "pg_hba.conf").write_text(
            "local all all peer\nhostssl netdoctor,netdoctor_legacy all 127.0.0.1/32 scram-sha-256\n",
            encoding="ascii",
        )
        options = f"-p {port} -h 127.0.0.1 -k {base} -c ssl=on -c ssl_cert_file={materials}/db.crt -c ssl_key_file={materials}/db.key -c log_min_error_statement=panic"
        invoke(env, "pg_ctl", "-D", data, "-l", base / "server.log", "-o", options, "-w", "start")
        try:
            run(base, env, port, config, materials, root)
        finally:
            invoke(env, "pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    main()
