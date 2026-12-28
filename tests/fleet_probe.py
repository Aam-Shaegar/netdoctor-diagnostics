import json
import ssl
import sys
import time
from pathlib import Path

import httpx
import psycopg
import pyotp

from common.files import secret
from deploy.company.database import install, ready
from deploy.company.health import inspect
from deploy.company.operations import operate
from deploy.company.plan import Deployment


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
    assert ready(root) == {"api": "nd_api", "worker": "nd_delivery"}
    info = operate("overview", root, owner, "north")
    assert info["before"]["state"] == "active" and info["totals"]["enabled_staff"] == 0
    print("Стенд с TLS и изолированными ролями создан")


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
        assert not status["installers"]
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
            data = {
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
            http.put(
                "/api/v1/company",
                headers={"Authorization": "Bearer " + account["token"]},
                json={"revision": 0, "profile": data},
            ).raise_for_status()
        result = inspect(plan, http)
        assert result == {
            "site": True,
            "profile": True,
            "installers": False,
            "alpha": True,
            "beta": True,
        }
        print(
            json.dumps(
                {**result, "operator": True, "tls_hosts": 4, "private_endpoints_hidden": True}
            )
        )


if __name__ == "__main__":
    if sys.argv[1:] == ["initialize"]:
        initialize()
    elif sys.argv[1:] == ["probe"]:
        inspect_deployment()
    else:
        raise SystemExit(2)
