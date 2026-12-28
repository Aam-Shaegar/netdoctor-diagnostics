import json
import os
import subprocess
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

import httpx
import psycopg

from common.site import Site
from control.lab import points, publish
from server.app import create
from tests.api_helpers import Harness, isolated, restricted
from tests.client import binary
from tests.live import issue, serve_at
from tests.test_accounting import impair


def seed(agent, api):
    actor = agent.post("sessions", json=api.credentials("another")).raise_for_status().json()
    agent.headers["Authorization"] = "Bearer " + actor["token"]
    agent.headers["X-ND-Client"] = "0.1.0"
    for i in range(3):
        case = (
            agent.post("cases", json={"reference": f"LAB-{i}", "line": f"pilot-{i}"})
            .raise_for_status()
            .json()
        )
        value = api.payload(issue(agent, case["id"]))
        impair(value)
        agent.post(
            "reports", json=value, headers={"Idempotency-Key": value["key"]}
        ).raise_for_status()
        agent.post(
            f"cases/{case['id']}/outcomes",
            json={
                "version": 1,
                "decision": "close",
                "line_result": "unavailable",
                "minutes": 6,
                "visit": i == 0,
            },
        ).raise_for_status()


def main():
    with (
        tempfile.TemporaryDirectory() as folder,
        isolated(os.environ["ND_TEST_DATABASE_URL"]) as dsn,
    ):
        root = Path(folder)
        api = Harness(dsn, root)
        with psycopg.connect(dsn) as conn:
            conn.execute(
                "UPDATE organizations SET minute_minor=350,visit_minor=5000,monthly_cap=75,line_minor=125"
            )

        def cabinet(port):
            site = Site(
                format="site.v1",
                organization="north",
                service=f"http://127.0.0.1:{port}",
                alpha="http://localhost:8711",
                beta="http://127.0.0.1:8712",
            )
            return create(restricted(dsn), api.key, lambda: api.now, site=site)

        with (
            serve_at(cabinet) as port,
            points((8711, 8712), env={"ND_INSTALL_ORIGIN": f"http://127.0.0.1:{port}"}) as (
                _,
                keys,
            ),
            httpx.Client(base_url=f"http://127.0.0.1:{port}/api/v1/", trust_env=False) as http,
        ):
            seed(http, api)
            payload = api.payload("")
            payload["summary"] = json.loads(
                subprocess.check_output(
                    [binary(), "replay"],
                    env={**os.environ, "ND_LOCAL_DIR": str(root / "synthetic")},
                )
            )
            dataset = {
                "origin": f"http://127.0.0.1:{port}",
                "epoch": int(api.now.timestamp()),
                "python": sys.executable,
                "auth": {
                    role: api.credentials(role, factor=role in ("supervisor", "admin"))
                    for role in ("agent", "engineer", "admin", "supervisor")
                },
                "sample": payload,
            }
            with httpx.Client(timeout=3, trust_env=False) as checks:
                publish(checks, keys, ("http://127.0.0.1:8711", "http://127.0.0.1:8712"))
            result = subprocess.run(
                ["node", "tests/portal.mjs"], input=json.dumps(dataset), text=True, check=False
            )
            if result.returncode:
                raise RuntimeError("Проверка кабинета завершилась с ошибкой")
            assert api.query("SELECT count(*) FROM incidents") == [(1,)]
            assert api.query("SELECT status,version FROM cases WHERE reference='LAB-42'") == [
                ("closed", 3)
            ]
            assert api.query("SELECT report_days FROM organizations WHERE slug='north'") == [(10,)]
            assert api.query("SELECT count(*) FROM active_lines") == [(4,)]
            assert api.query("SELECT count(*) FROM company_profiles") == [(5,)]
            assert api.query("SELECT role FROM staff WHERE login='new-agent'") == [("agent",)]
            assert not api.query("SELECT 1 FROM invitations")
            api.now += timedelta(seconds=75)
            users = {
                role: api.credentials(role, factor=True)
                for role in ("agent", "admin", "supervisor")
            }
            subprocess.run(
                ["node", "tests/money.mjs"],
                input=json.dumps({"origin": dataset["origin"], "auth": users}),
                text=True,
                check=True,
                timeout=85,
            )
            assert api.query("SELECT code,digits FROM accounting_units") == [("NDT", 2)]
            print(
                "Состояния карточек, инцидента, политик и четырёх линий подтверждены в PostgreSQL"
            )


if __name__ == "__main__":
    main()
