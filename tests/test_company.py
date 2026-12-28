import asyncio
import base64
from datetime import timedelta
from uuid import uuid4

import httpx
import psycopg
import pytest
from pydantic import ValidationError

from common.site import Site
from server.app import create
from server.database import migrate
from server.lifecycle import access, retire
from server.transport.company import Profile
from tests.api_helpers import Harness, isolated, restricted

DEMO = {
    "format": "profile.v1",
    "name": "Северная связь",
    "initials": "СС",
    "palette": "blue",
    "greeting": "Здесь можно проверить подключение",
    "phone": "",
    "support_url": "https://support.example.org/help",
    "hours": "По будням",
    "logo": None,
}
CONFIG = {
    "format": "site.v1",
    "organization": "north",
    "service": "https://service.example.org",
    "alpha": "https://a.example.org",
    "beta": "https://b.example.org",
}


def test_site_boundaries(monkeypatch, tmp_path):
    site = Site.model_validate(CONFIG)
    file = tmp_path / "site"
    file.write_text(site.model_dump_json())
    assert Site.load(file) == site
    file.write_bytes(b" " * 4097)
    with pytest.raises(ValueError):
        Site.load(file)
    for invalid in (
        "https://localhost",
        "https://not.localhost",
        "http://localhost:8710",
        "https://server.example.org/report",
        "https://a..example.org",
        "https://a.-example.org",
        "https://a.example.org:443",
        "https://a.example.org:8910",
        "https://server.example.org:65536",
        "https://example.org#other",
        "https://example.org?x",
        "https://example.org/",
        "https://127.0.0.1",
    ):
        with pytest.raises(ValidationError):
            Site.model_validate({**CONFIG, "service": invalid})
    with pytest.raises(ValueError):
        create("", b"", site=site, web_point=CONFIG["beta"])
    local = {
        **CONFIG,
        "service": "http://127.0.0.1:8710",
        "alpha": "http://localhost:8711",
        "beta": "http://127.0.0.1:8712",
    }
    assert Site.model_validate(local).local
    with pytest.raises(ValidationError):
        Site.model_validate({**local, "beta": local["service"]})
    monkeypatch.setenv("ND_ENV", "production")
    with pytest.raises(ValidationError):
        Site.model_validate(local)


def test_profile_fields():
    pixels = base64.b64encode(bytes(96 * 96 * 4)).decode()
    profile = Profile.model_validate(
        {**DEMO, "name": "Я" * 56, "logo": pixels, "phone": "+0 000 000-00-00"}
    )
    assert profile.logo == pixels
    for changes in (
        {"name": "Я" * 57},
        {"name": "  "},
        {"greeting": "\u202e"},
        {"hours": "<script>"},
        {"phone": "+123"},
        {"support_url": "javascript:alert(1)"},
        {"support_url": "https://localhost"},
        {"support_url": "https://example.org/../../login"},
        {"support_url": "https://example.org/?private"},
        {"site": CONFIG},
        {"format": "site.v1"},
        {"palette": "url()"},
        {"logo": pixels[1:]},
        {"logo": "!" * 49152},
    ):
        with pytest.raises(ValidationError):
            Profile.model_validate({**DEMO, **changes})


@pytest.mark.anyio
async def test_history_is_limited_and_isolated(api):
    north = await api.login("admin", factor=True)
    south = await api.login("admin", "south", factor=True)
    staff = await api.login()
    assert (await api.http.get("http://localhost/install/company.json")).json() is None
    assert (await api.http.get("company", headers=staff)).status_code == 403
    assert (await api.http.post("company/preview", headers=staff, json=DEMO)).status_code == 403
    assert (await api.http.post("company/preview", headers=north, json=DEMO)).json() == DEMO
    assert (await api.http.get("company", headers=north)).json()["history"] == []
    change = {"revision": 0, "profile": DEMO}
    assert (await api.http.put("company", headers=staff, json=change)).status_code == 403
    responses = await asyncio.gather(
        *(api.http.put("company", headers=north, json=change) for _ in range(3))
    )
    assert sorted(result.status_code for result in responses) == [200, 409, 409]
    for version in range(1, 7):
        response = await api.http.put(
            "company",
            headers=north,
            json={"revision": version, "profile": {**DEMO, "name": f"Север {version}"}},
        )
        assert response.json() == {"revision": version + 1}
    records = (await api.http.get("company", headers=north)).json()["history"]
    assert [row["revision"] for row in records] == [7, 6, 5, 4, 3]
    assert (await api.http.get("company", headers=south)).json()["history"] == []
    assert (await api.http.put("company", headers=north, json=change)).status_code == 409
    assert api.query("SELECT count(*) FROM company_profiles") == [(5,)]
    assert api.query("SELECT count(*) FROM audit_events WHERE kind='company.updated'") == [(7,)]
    with psycopg.connect(restricted(api.dsn)) as conn:
        if conn.execute("SELECT current_user").fetchone()[0] == "nd_api":
            assert conn.execute("SELECT count(*) FROM company_profiles").fetchone() == (0,)
    api.now += timedelta(minutes=5)
    assert (await api.http.put("company", headers=south, json=change)).status_code == 403
    access(api.dsn, "north", "suspend")
    retire(api.dsn, "north", "north")
    assert api.query("SELECT count(*) FROM company_profiles") == [(0,)]


@pytest.mark.anyio
async def test_public_profile_and_bound_site(api):
    south = await api.login("agent", "south")
    case = await api.case(south)
    payload = await api.report(south, case)
    app = create(restricted(api.dsn), api.key, lambda: api.now, site=Site.model_validate(CONFIG))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=CONFIG["service"] + "/api/v1/",
            headers={"X-ND-Client": "0.1.0"},
        ) as client,
    ):
        assert (await client.get(CONFIG["service"] + "/install/company.json")).json()[
            "profile"
        ] is None
        assert (await client.get("cases", headers=south)).status_code == 401
        assert (
            await client.post("sessions", json=api.credentials("agent", "south"))
        ).status_code == 401
        link = {"Idempotency-Key": payload["key"]}
        assert (await client.post("reports", json=payload, headers=link)).status_code == 410
        received = (await api.send(payload)).json()
        assert (await client.post("reports", json=payload, headers=link)).status_code == 409
        proof = {"Authorization": "Bearer " + payload["revoke_key"]}
        assert (await client.delete("reports/" + received["id"], headers=proof)).status_code == 404
        assert (
            await client.post("report-operations/" + payload["key"] + "/receipt", headers=proof)
        ).status_code == 404
        assert len((await api.http.get("cases/" + case, headers=south)).json()["reports"]) == 1
        north = await api.login("admin", factor=True)
        assert (
            await client.put("company", headers=north, json={"revision": 0, "profile": DEMO})
        ).status_code == 200
        public = (await client.get(CONFIG["service"] + "/install/company.json")).json()
        assert public["profile"] == DEMO and public["site"] == CONFIG
        assert "0.2.0" in public["allowed_clients"]
        agent = await api.login()
        record = await api.case(agent, "sample-2")
        body = await api.report(agent, record)
        signed = {
            "X-ND-Client": "0.2.0",
            "Idempotency-Key": body["key"],
            "X-ND-Retention-Days": "2",
        }
        wrong = "companies/" + str(uuid4()) + "/"
        right = "companies/" + public["installation"] + "/"
        assert (await client.post(wrong + "reports", json=body, headers=signed)).status_code == 410
        assert (
            await api.http.post(right + "reports", json=body, headers=signed)
        ).status_code == 410
        invalid = {**signed, "X-ND-Retention-Days": "15"}
        assert (await client.post(right + "reports", json=body, headers=invalid)).status_code == 422
        sent = (await client.post(right + "reports", json=body, headers=signed)).json()
        assert sent["expires_ms"] == int((api.now + timedelta(days=2)).timestamp() * 1000)
        assert (await client.post(right + "reports", json=body, headers=signed)).json() == sent
        changed = {**signed, "X-ND-Retention-Days": "14"}
        assert (await client.post(right + "reports", json=body, headers=changed)).status_code == 409
        operation = "report-operations/" + body["key"] + "/receipt"
        proof = {"Authorization": "Bearer " + body["revoke_key"]}
        assert (await client.post(wrong + operation, headers=proof)).status_code == 410
        assert (await client.post(right + operation, headers=proof)).json() == sent
        assert (
            await client.delete(right + "reports/" + sent["id"], headers=proof)
        ).status_code == 204
        assert public["report_days"] == 14 and public["revision"] == 1
        assert set(public) == {
            "format",
            "site",
            "installation",
            "revision",
            "profile",
            "report_days",
            "grant_seconds",
            "allowed_clients",
        }
        assert (await client.get(CONFIG["service"] + "/health/ready")).status_code == 200
        access(api.dsn, "north", "suspend")
        assert (await client.get(CONFIG["service"] + "/health/ready")).status_code == 503
        assert (await client.get(CONFIG["service"] + "/install/company.json")).status_code == 503


def test_company_migration_preserves_accounts(database, tmp_path):
    with isolated(database, through="008_review.sql") as old:
        api = Harness(old, tmp_path)
        before = api.query("SELECT org,id,login,credential FROM staff ORDER BY org,id")
        assert migrate(old)[0] == "009_company.sql"
        assert not migrate(old)
        assert api.query("SELECT org,id,login,credential FROM staff ORDER BY org,id") == before
        assert not api.query("SELECT * FROM company_profiles")


def test_client_migration_changes_only_the_default(database):
    with isolated(database, through="010_team.sql") as old:
        with psycopg.connect(old) as conn:
            conn.execute(
                "INSERT INTO organizations (id,slug,allowed_clients) VALUES (%s,'before',ARRAY['0.1.0'])",
                (uuid4(),),
            )
        assert migrate(old, through="011_client.sql") == ["011_client.sql"]
        with psycopg.connect(old) as conn:
            conn.execute("INSERT INTO organizations(id,slug) VALUES (%s,'after')", (uuid4(),))
            assert conn.execute(
                "SELECT slug,allowed_clients FROM organizations ORDER BY slug"
            ).fetchall() == [("after", ["0.1.0", "0.2.0"]), ("before", ["0.1.0"])]
        assert not migrate(old, through="011_client.sql")


@pytest.mark.anyio
async def test_readiness_only_uses_the_current_organization_and_recent_worker(api):
    north = await api.login("admin", factor=True)
    south = await api.login("admin", "south", factor=True)
    agent = await api.login()
    assert (await api.http.get("company/readiness", headers=agent)).status_code == 403
    assert (await api.http.get("company/readiness")).status_code == 401
    first = (await api.http.get("company/readiness", headers=north)).raise_for_status().json()
    assert not first["worker"] and not first["profile_revision"] and not first["report_received"]
    assert first["agents"] == 2 and first["supervisors"] == first["engineers"] == 1
    assert first["site"] is None
    (
        await api.http.put("company", headers=north, json={"profile": DEMO, "revision": 0})
    ).raise_for_status()
    payload = await api.report(agent, await api.case(agent))
    (await api.send(payload)).raise_for_status()
    with psycopg.connect(api.dsn) as conn:
        conn.execute(
            "INSERT INTO delivery_health(checked_at,pending,failed) VALUES (clock_timestamp(),0,0)"
        )
    revised = (await api.http.get("company/readiness", headers=north)).raise_for_status().json()
    other = (await api.http.get("company/readiness", headers=south)).raise_for_status().json()
    assert revised["worker"] and revised["report_received"] and revised["contact"]
    assert (
        revised["profile_revision"] == 1
        and other["profile_revision"] == 0
        and not other["report_received"]
    )
    assert all(
        value not in str(revised)
        for value in (DEMO["name"], payload["revoke_key"], "session_id", "login", "receipt_id")
    )
    with psycopg.connect(api.dsn) as conn:
        conn.execute(
            "UPDATE delivery_health SET checked_at=clock_timestamp()-interval '181 seconds'"
        )
    assert not (await api.http.get("company/readiness", headers=north)).json()["worker"]


@pytest.mark.anyio
@pytest.mark.parametrize("order", ["cancel_first", "arrived", "withdrawn", "concurrent"])
async def test_bound_cancellation_is_final_for_either_delivery_order(api, order):
    agent = await api.login()
    case = await api.case(agent)
    body = await api.report(agent, case, training=True)
    proof = {"Authorization": "Bearer " + body["revoke_key"]}
    signed = {
        "X-ND-Client": "0.2.0",
        "Idempotency-Key": body["key"],
        "X-ND-Retention-Days": "2",
    }
    app = create(restricted(api.dsn), api.key, lambda: api.now, site=Site.model_validate(CONFIG))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=CONFIG["service"] + "/api/v1/",
        ) as client,
    ):
        public = (await client.get(CONFIG["service"] + "/install/company.json")).json()
        assigned = "companies/" + public["installation"] + "/"
        wrong = "companies/" + str(uuid4()) + "/"
        reports = assigned + "reports"
        op = "report-operations/" + body["key"]
        abort = assigned + op
        locate = abort + "/receipt"
        assert (await client.delete(wrong + op, headers=proof)).status_code == 410
        assert not api.query("SELECT operation FROM cancelled_operations")
        if order == "concurrent":
            upload, stop = await asyncio.gather(
                client.post(reports, json=body, headers=signed),
                client.delete(abort, headers=proof),
            )
            assert upload.status_code in {200, 410}
            assert stop.status_code == 204
        elif order != "cancel_first":
            sent = (await client.post(reports, json=body, headers=signed)).raise_for_status().json()
            assert (await client.delete(abort, headers=agent)).status_code == 404
            assert (await client.post(locate, headers=proof)).json() == sent
            assert api.query("SELECT training FROM report_bodies") == [(True,)]
            if order == "withdrawn":
                revoke = "reports/" + sent["id"] + "/revoke"
                assert (await client.post(wrong + revoke, headers=proof)).status_code == 410
                assert (await client.post(assigned + revoke, headers=agent)).status_code == 404
                assert api.query("SELECT training FROM report_bodies") == [(True,)]
                for _ in range(2):
                    assert (await client.post(assigned + revoke, headers=proof)).status_code == 204
                assert (await client.post(locate, headers=proof)).json() == {
                    **sent,
                    "status": "revoked",
                }
                assert (await client.post(reports, json=body, headers=signed)).status_code == 410
                assert api.query("SELECT training FROM report_bodies") == [(False,)]
                assert not api.query("SELECT receipt_id FROM observations")
                assert not (await client.get("cases/" + case, headers=agent)).json()["reports"]
        if order != "concurrent":
            assert (await client.delete(abort, headers=proof)).status_code == 204
        for retry in (False, True):
            if retry:
                assert (await client.delete(abort, headers=proof)).status_code == 204
            assert not api.query("SELECT receipt_id FROM report_bodies")
            assert not api.query("SELECT receipt_id FROM observations")
            assert not api.query("SELECT id FROM receipts WHERE erased_at IS NULL")
            assert not (await client.get("cases/" + case, headers=agent)).json()["reports"]
            assert (await client.post(reports, json=body, headers=signed)).status_code == 410
            assert (await client.post(locate, headers=proof)).status_code == 404
