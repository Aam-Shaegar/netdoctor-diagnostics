import json
import os
import secrets
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
import pyotp
import pytest
from cryptography.fernet import Fernet
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from server.adapters import Vault
from server.app import create
from server.database import migrate
from server.domain import Role
from server.lifecycle import onboard


def restricted(dsn, role="nd_api"):
    if not os.getenv("ND_TEST_GROUPS"):
        return dsn
    assert role in {"nd_api", "nd_delivery"}
    options = conninfo_to_dict(dsn).get("options", "")
    return make_conninfo(dsn, options=options + " -c role=" + role)


@contextmanager
def isolated(dsn, through=None):
    name = "nd_test_" + uuid4().hex
    schema = sql.Identifier(name)
    with psycopg.connect(dsn, autocommit=True) as conn:
        if not conn.info.dbname.endswith("_test"):
            raise ValueError("Используйте только отдельную БД с суффиксом _test")
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            active = make_conninfo(dsn, options=f"-c search_path={name}")
            assert migrate(active, through)
            assert not migrate(active, through)
            if through is None and (expected := os.getenv("ND_TEST_GROUPS")):
                if not expected.startswith("/tmp/nd-pg-") or conn.info.host != expected:
                    raise RuntimeError("Права меняются только во временном кластере тестов")
                with psycopg.connect(active) as owner:
                    owner.execute((Path(__file__).parents[1] / "deploy/roles.sql").read_text())
                    owner.execute(
                        sql.SQL(
                            "GRANT USAGE ON SCHEMA {} TO nd_api, nd_delivery, nd_review"
                        ).format(schema)
                    )
            yield active
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


@pytest.fixture
def database():
    dsn = os.getenv("ND_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Не задана ND_TEST_DATABASE_URL")
    with isolated(dsn) as active:
        yield active


class Harness:
    def __init__(self, dsn: str, directory: Path):
        self.now = datetime.now(UTC)
        self.dsn = dsn
        self.key = Fernet.generate_key()
        self.vault = Vault(self.key)
        self.auth = {}
        users = {role.value: role for role in Role}
        users["another"] = Role.AGENT
        for org in ("north", "south"):
            destination = directory / org
            onboard(dsn, self.vault, org, users, destination)
            self.auth[org] = json.loads(destination.read_text())

    def credentials(self, login="agent", org="north", factor=False):
        raw = self.auth[org][login]
        data = {k: raw[k] for k in ("organization", "login", "credential")}
        if factor:
            data["otp"] = pyotp.TOTP(raw["factor"]).at(self.now)
        return data

    async def login(self, login="agent", org="north", factor=False):
        response = await self.http.post("sessions", json=self.credentials(login, org, factor))
        assert response.status_code == 201
        return {"Authorization": "Bearer " + response.json()["token"]}

    async def case(self, headers, reference="T-1", line="LN-test"):
        response = await self.http.post(
            "cases", json={"reference": reference, "line": line}, headers=headers
        )
        assert response.status_code == 201
        return response.json()["id"]

    async def issue(self, headers, case, seconds=600):
        response = await self.http.post(
            "report-links", json={"case_id": case, "seconds": seconds}, headers=headers
        )
        assert response.status_code == 201
        return response.json()

    async def report(self, headers, case, training=False):
        link = await self.issue(headers, case)
        return self.payload(link["code"], training)

    def payload(self, code, training=False):
        series = {
            "attempts": 5,
            "missed": 0,
            "loss": 0.0,
            "median_ms": 11.0,
            "p95_ms": 13,
            "spread_ms": 4,
            "missing": {},
        }
        window = {
            "start_ms": 0,
            "duration_ms": 10_000,
            "medium": "ethernet",
            "vpn": False,
            "radio_dbm": None,
            "radio_missing": "unsupported",
            "change": "start",
            "marks_ms": [5000],
            "gateway": series,
            "alpha": series,
            "beta": series,
            "dns": series,
            "health": ["up", "up"],
            "simultaneous": 0.0,
            "load_bytes": 0,
            "deviation_ms": None,
        }
        return {
            "key": str(uuid4()),
            "code": code,
            "permission": {
                "support": True,
                "training": training,
                "expires_ms": int((self.now + timedelta(minutes=10)).timestamp() * 1000),
            },
            "summary": {
                "session": str(uuid4()),
                "schema": "diagnose.v1",
                "hour_utc": int(self.now.timestamp()) // 3600,
                "symptom": "disconnect",
                "intervals": [window],
                "first": {
                    "cause": None,
                    "action": "observe",
                    "evidence": "no_deviation",
                    "model": None,
                    "confidence": None,
                },
                "refined": None,
            },
            "revoke_key": secrets.token_hex(32),
        }

    async def send(self, payload):
        return await self.http.post(
            "reports", json=payload, headers={"Idempotency-Key": payload["key"]}
        )

    def query(self, query, values=()):
        with psycopg.connect(self.dsn) as conn:
            return conn.execute(query, values).fetchall()


@pytest.fixture
async def api(database, tmp_path):
    harness = Harness(database, tmp_path)
    app = create(restricted(database), harness.key, lambda: harness.now)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://localhost/api/v1/",
            headers={"X-ND-Client": "0.1.0"},
        ) as client,
    ):
        harness.http = client
        yield harness
