import json
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import UUID

import httpx
import psycopg
import pyotp

from common.files import private, secret
from deploy.company.database import install, ready
from deploy.company.health import inspect
from deploy.company.operations import operate
from deploy.company.plan import Deployment
from deploy.company.verification import reference, verify_site

PROFILE = {
    "name": "Тестовый оператор",
    "initials": "ТО",
    "palette": "blue",
    "format": "profile.v1",
    "phone": "",
    "hours": "",
    "greeting": "",
    "support_url": "",
    "logo": None,
}
SETUP = {
    "format": "setup.v1",
    "profile": PROFILE,
    "unit": None,
    "terms": {
        "grant_seconds": 600,
        "report_days": 14,
        "minute_minor": 0,
        "visit_minor": 0,
        "line_minor": 0,
        "setup_minor": 0,
        "monthly_cap": 0,
    },
}


def initialize():
    root = Path("/kit")
    owner = Path("/owner")
    with psycopg.connect(
        host="db.example.org",
        user="postgres",
        dbname="postgres",
        password=secret(Path("/password")).decode(),
        autocommit=True,
        connect_timeout=5,
        sslmode="verify-full",
        channel_binding="require",
        sslrootcert="/trust",
    ) as conn:
        verifier = conn.pgconn.encrypt_password(
            secret(owner), b"nd_owner", b"scram-sha-256"
        ).decode()
        conn.execute(
            psycopg.sql.SQL("CREATE ROLE nd_owner CREATEROLE LOGIN PASSWORD {}").format(
                psycopg.sql.Literal(verifier)
            )
        )
        conn.execute("CREATE DATABASE netdoctor OWNER nd_owner")
        assert install(root, owner, "north")
        conn.execute("ALTER ROLE nd_owner NOCREATEROLE")
        assert conn.execute(
            "SELECT rolcreaterole FROM pg_roles WHERE rolname='nd_owner'"
        ).fetchone() == (False,)
    assert ready(root) == {"api": "nd_api", "worker": "nd_delivery"}
    info = operate("overview", root, owner, "north")
    assert info["before"]["state"] == "active" and info["totals"]["enabled_staff"] == 0
    with tempfile.TemporaryDirectory(dir="/expected") as folder:
        target = Path(folder) / "rights.ndp"
        proof = operate(
            "export-privacy",
            root,
            owner,
            "north",
            out=target,
            installation=UUID(info["before"]["installation"]),
        )["privacy"]
        assert proof["receipts"] == 0 and proof["format"] == "privacy.v1"
        assert not target.stat().st_mode & 0o077 and len(target.read_bytes()) > 0
    private(Path("/expected/installation"), info["before"]["installation"].encode())
    private(Path("/expected/setup.json"), json.dumps(SETUP).encode())
    print("Стенд с TLS и изолированными ролями создан. Проверены обзор и права без CREATEROLE.")


def inspect_deployment():
    plan = Deployment.load(Path("/plan"))
    with httpx.Client(
        base_url=plan.site.service,
        verify=ssl.create_default_context(cafile="/trust"),
        trust_env=False,
        follow_redirects=False,
        timeout=4,
    ) as http:
        end = time.monotonic() + 80
        status = {}
        while time.monotonic() < end:
            status = inspect(plan, http)
            if status["site"] and status["alpha"] and status["beta"]:
                break
            time.sleep(2)
        assert status["site"] and status["alpha"] and status["beta"], status
        paired = Path("/approved").is_dir()
        assert status["installers"] == paired, status
        for page in ("/portal/", "/install/"):
            assert http.get(page).status_code == 200
        studio = http.get("/portal/NetDoctor.html").raise_for_status()
        assert studio.headers["content-disposition"].startswith("attachment;")
        assert studio.headers["content-type"] == "application/octet-stream"
        assert studio.content == Path("dist/studio/NetDoctor.html").read_bytes()
        pilot = http.get("/portal/Pilot.html").raise_for_status()
        assert pilot.headers["content-disposition"].startswith("attachment;")
        assert pilot.headers["content-type"] == "application/octet-stream"
        assert pilot.content == Path("dist/pilot/NetDoctor.html").read_bytes()
        for internal in ("/metrics", "/health/ready", "/internal/v1/witness"):
            assert http.get(internal).status_code == 404
        for url in (plan.site.alpha, plan.site.beta):
            assert http.post(url + "/internal/v1/witness", json={}).status_code == 404
        if not status["profile"]:
            invite = json.loads(secret(Path("/invite")))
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
            http.put(
                "/api/v1/company",
                headers={"Authorization": "Bearer " + account["token"]},
                json={"revision": 0, "profile": PROFILE},
            ).raise_for_status()
        result = inspect(plan, http)
        assert result == {
            "site": True,
            "profile": True,
            "installers": paired,
            "alpha": True,
            "beta": True,
        }
        approved = reference(
            plan,
            UUID(Path("/expected/installation").read_text()),
            Path("/expected/setup.json"),
            services_only=not paired,
            catalog=Path("/approved") if paired else None,
            trust=Path("/public-key") if paired else None,
        )
        report = verify_site(approved, http)
        assert report["status"] == "matched", report
        args = (
            ["--catalog", "/approved", "--trust", "/public-key"]
            if paired
            else ["--bundle", "/manifest", "--services-only"]
        )
        response = subprocess.run(
            [
                sys.executable,
                "-m",
                "deploy.company",
                "verify-site",
                "--plan",
                "/plan",
                "--setup",
                "/expected/setup.json",
                "--ca-file",
                "/trust",
                "--confirm-installation",
                str(approved.installation),
                *args,
            ],
            text=True,
            capture_output=True,
            timeout=40,
            check=False,
        )
        assert response.returncode == 0, (response.returncode, response.stdout[:800])
        final = json.loads(response.stdout)
        assert final["checks"] == report["checks"] and final["scope"] == report["scope"]
        print(
            json.dumps(
                {
                    **result,
                    "operator": True,
                    "tls_hosts": 4,
                    "private_endpoints_hidden": True,
                    "actual_checks": report,
                }
            )
        )


if __name__ == "__main__":
    if sys.argv[1:] == ["initialize"]:
        initialize()
    elif sys.argv[1:] == ["probe"]:
        inspect_deployment()
    else:
        raise SystemExit(2)
