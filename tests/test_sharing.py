import asyncio
import copy
import secrets
from datetime import timedelta
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql

from common.files import private, secret
from server.database import Database, migrate
from server.service import Service

pytestmark = pytest.mark.anyio


async def test_nd07_expiry_attempts_and_cancel(api):
    agent = await api.login()
    case = await api.case(agent)
    old = await api.report(agent, case)
    api.now += timedelta(minutes=11)
    assert (await api.send(old)).status_code == 410
    old["permission"] = api.payload(old["code"])["permission"]
    assert (await api.send(old)).status_code == 410
    fresh = await api.report(agent, case)
    for _ in range(5):
        suffix = "Z" if fresh["code"][-1] != "Z" else "Y"
        assert (await api.send({**fresh, "code": fresh["code"][:-1] + suffix})).status_code == 410
    assert (await api.send(fresh)).status_code == 410
    link = await api.issue(agent, case, 30)
    assert (await api.http.delete("report-links/" + link["id"], headers=agent)).status_code == 204
    assert (await api.send(api.payload(link["code"]))).status_code == 410
    assert (await api.http.get("cases/" + case, headers=agent)).json()["reports"] == []
    assert api.query("SELECT max(attempts) FROM grants") == [(5,)]


async def test_nd08_concurrent_replay_and_identical_receipt(api):
    agent = await api.login()
    case = await api.case(agent)
    body = await api.report(agent, case)
    replies = await asyncio.gather(*(api.send(body) for _ in range(8)))
    assert [r.status_code for r in replies] == [200] * 8
    assert all(r.json() == replies[0].json() for r in replies)
    receipt = replies[0].json()
    assert receipt["status"] == "linked"
    assert receipt["expires_ms"] == int((api.now + timedelta(days=14)).timestamp() * 1000)
    assert api.query("SELECT count(*) FROM receipts") == [(1,)]
    assert api.query("SELECT count(*) FROM report_bodies WHERE training") == [(0,)]
    assert api.query("SELECT count(*) FROM audit_events WHERE kind='report.linked'") == [(1,)]
    detail = (await api.http.get("cases/" + case, headers=agent)).json()
    assert len(detail["reports"]) == 1
    assert detail["reports"][0]["summary"] == body["summary"]
    assert "revoke_key" not in str(detail)
    for value in ({"session": str(uuid4())}, {"symptom": "call"}):
        changed = copy.deepcopy(body)
        changed["summary"].update(value)
        assert (await api.send(changed)).status_code == 409
    changed = copy.deepcopy(body)
    changed["permission"]["training"] = True
    assert (await api.send(changed)).status_code == 409
    assert (await api.send({**body, "key": str(uuid4())})).status_code == 410
    other = await api.case(agent, "T-2")
    alternative = await api.report(agent, other)
    assert (await api.send({**body, "code": alternative["code"]})).status_code == 409
    assert (await api.http.get("cases/" + other, headers=agent)).json()["reports"] == []
    api.now += timedelta(minutes=11)
    assert (await api.send(body)).json() == receipt


async def test_transaction_rollback_and_competing_operations(api):
    agent = await api.login()
    case = await api.case(agent)
    body = await api.report(agent, case)
    with psycopg.connect(api.dsn) as conn:
        conn.execute("ALTER TABLE report_bodies ADD CONSTRAINT test_failure CHECK (false)")
    reply = await api.send(body)
    assert reply.status_code == 503 and reply.json() == {"error": "dependency_unavailable"}
    assert api.query("SELECT count(*) FROM receipts") == [(0,)]
    assert api.query("SELECT count(*) FROM grants WHERE consumed_at IS NOT NULL") == [(0,)]
    with psycopg.connect(api.dsn) as conn:
        conn.execute("ALTER TABLE report_bodies DROP CONSTRAINT test_failure")
    replies = await asyncio.gather(api.send(body), api.send({**body, "key": str(uuid4())}))
    assert sorted(r.status_code for r in replies) == [200, 410]


async def test_tenant_owner_and_role_boundaries(api):
    north = await api.login()
    south = await api.login(org="south")
    another = await api.login("another")
    engineer = await api.login("engineer")
    case = await api.case(north)
    other = await api.case(south)
    assert case != other
    value = await api.report(north, case, True)
    assert (await api.send(value)).status_code == 200
    assert (await api.http.get("cases/" + case)).status_code == 401
    for identity in (south, another):
        assert (await api.http.get("cases/" + case, headers=identity)).status_code == 404
        assert (
            await api.http.post("report-links", json={"case_id": case}, headers=identity)
        ).status_code == 404
        assert all(
            row["id"] != case for row in (await api.http.get("cases", headers=identity)).json()
        )
    assert (await api.http.get("cases/" + case, headers=engineer)).status_code == 403
    assert (await api.http.get("cases/" + other, headers=south)).json()["reports"] == []
    assert (await api.http.delete("sessions", headers=north)).status_code == 204
    assert (await api.http.get("cases", headers=north)).status_code == 401


async def test_rls_as_non_owner(api):
    for name in ("north", "south"):
        agent = await api.login(org=name)
        case = await api.case(agent)
        assert (await api.send(await api.report(agent, case))).status_code == 200
    with psycopg.connect(api.dsn) as conn:
        if not conn.execute(
            "SELECT rolcreaterole OR rolsuper FROM pg_roles WHERE rolname=current_user"
        ).fetchone()[0]:
            pytest.skip("Для тестового NOLOGIN требуется CREATEROLE")
        tenant = conn.execute("SELECT id FROM organizations WHERE slug='south'").fetchone()[0]
        schema = conn.execute("SELECT current_schema()").fetchone()[0]
        reader = sql.Identifier("nd_reader_" + uuid4().hex)
        conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(reader))
        conn.execute(
            sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), reader)
        )
        conn.execute(sql.SQL("GRANT SELECT ON cases,report_bodies TO {}").format(reader))
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(reader))
        assert not conn.execute("SELECT org FROM cases").fetchall()
        conn.execute("SELECT set_config('netdoctor.org',%s,true)", (str(tenant),))
        assert conn.execute("SELECT org FROM cases").fetchall() == [(tenant,)]
        assert conn.execute("SELECT org FROM report_bodies").fetchall() == [(tenant,)]
        conn.rollback()


async def test_revocation_erasure_and_purge(api):
    agent = await api.login()
    case = await api.case(agent)
    value = await api.report(agent, case, True)
    receipt = (await api.send(value)).json()
    rid = UUID(receipt["id"])
    database = Database(api.dsn)
    database.start()
    try:
        org = api.query("SELECT org FROM receipts")[0][0]
        assert (
            api.query(
                "SELECT receipt_id FROM label_evidence WHERE org=%s AND expires_at>%s",
                (org, api.now),
            )
            == []
        )
        key = {"Authorization": "Bearer " + value["revoke_key"]}
        route = "reports/" + str(rid)
        assert (await api.http.delete(route, headers=agent)).status_code == 404
        assert (await api.http.post(route + "/revoke", headers=key)).status_code == 204
        assert (await api.http.get("cases/" + case, headers=agent)).json()["reports"] == []
        assert (await api.send(value)).status_code == 410
        assert (
            api.query(
                "SELECT receipt_id FROM label_evidence WHERE org=%s AND expires_at>%s",
                (org, api.now),
            )
            == []
        )
        for _ in range(2):
            assert (await api.http.delete(route, headers=key)).status_code == 204
        assert api.query("SELECT count(*) FROM report_bodies") == [(0,)]
        assert (await api.send(await api.report(agent, case))).status_code == 200
        api.now += timedelta(days=14)
        agent = await api.login()
        assert (await api.http.get("cases/" + case, headers=agent)).json()["reports"] == []
        service = Service(database, api.vault, lambda: api.now)
        assert service.purge() == 2 and service.purge() == 0
        assert not api.query("SELECT id FROM grants")
        assert not api.query("SELECT receipt_id FROM report_bodies")
    finally:
        database.close()


async def test_invalid_contract_no_sensitive_echo_and_rate_limit(api):
    agent = await api.login()
    case = await api.case(agent)
    original = await api.report(agent, case)
    for extra in ({"network_name": "forbidden"}, {"radio_dbm": -60}, {"marks_ms": [30000]}):
        body = copy.deepcopy(original)
        body["summary"]["intervals"][0].update(extra)
        result = await api.send(body)
        assert result.status_code == 422 and result.json() == {"error": "invalid_input"}
    altered = copy.deepcopy(original)
    altered["summary"]["intervals"][0]["alpha"]["loss"] = 1.0
    assert (await api.send(altered)).status_code == 422
    altered = copy.deepcopy(original)
    altered["permission"]["support"] = False
    assert (await api.send(altered)).status_code == 403
    altered["permission"]["support"] = "false"
    assert (await api.send(altered)).status_code == 422
    assert (await api.http.post("reports", json=original)).status_code == 422
    assert (
        await api.http.post("reports", json=original, headers={"Idempotency-Key": str(uuid4())})
    ).status_code == 409
    assert (await api.http.post("reports", content=b"x" * 140000)).status_code == 413
    assert (await api.send(original)).status_code == 200
    responses = [await api.send(original) for _ in range(30)]
    assert responses[-1].status_code == 429
    assert not api.query("SELECT receipt_id FROM report_bodies WHERE training")


async def test_privileged_login_totp_replay_and_expiry(api):
    assert (await api.http.post("sessions", json=api.credentials("admin"))).status_code == 401
    admin = await api.login("admin", factor=True)
    again = await api.http.post("sessions", json=api.credentials("admin", factor=True))
    assert again.status_code == 401
    assert (await api.http.get("cases", headers=admin)).status_code == 403
    api.now += timedelta(hours=8)
    assert (await api.http.get("cases", headers=admin)).status_code == 401
    invalid = api.credentials("agent")
    invalid["credential"] = secrets.token_urlsafe(32)
    assert (await api.http.post("sessions", json=invalid)).status_code == 401


async def test_migrations_readiness_and_keys(api, tmp_path):
    path = tmp_path / "vault"
    private(path, api.key)
    assert secret(path) == api.key
    with pytest.raises(FileExistsError):
        private(path, api.key)
    assert not migrate(api.dsn)
    assert (await api.http.get("http://localhost/health/ready")).status_code == 200
    with psycopg.connect(api.dsn) as conn:
        conn.execute("UPDATE schema_versions SET digest='changed'")
    with pytest.raises(RuntimeError, match="Изменилась"):
        migrate(api.dsn)
    assert (await api.http.get("http://localhost/health/ready")).status_code == 503


async def test_abort_before_and_after_lost_reply(api):
    agent = await api.login()
    case = await api.case(agent)
    for received in (False, True):
        body = await api.report(agent, case)
        operation = "report-operations/" + body["key"]
        key = {"Authorization": "Bearer " + body["revoke_key"]}
        if received:
            receipt = (await api.send(body)).json()
            assert (await api.http.post(operation + "/receipt", headers=agent)).status_code == 404
            assert (await api.http.post(operation + "/receipt", headers=key)).json() == receipt
            assert (await api.http.delete(operation, headers=agent)).status_code == 404
        assert (await api.http.delete(operation, headers=key)).status_code == 204
        assert (await api.send(body)).status_code == 410
        assert (await api.http.post(operation + "/receipt", headers=key)).status_code == 404
        assert not api.query("SELECT receipt_id FROM report_bodies")


async def test_optional_tcp_preserves_old_retry_and_is_validated_if_present(api):
    from server.adapters import fingerprint

    agent = await api.login()
    case = await api.case(agent)
    old = await api.report(agent, case)
    old_hash = fingerprint({"client": "0.1.0", **old})
    receipt = (await api.send(old)).raise_for_status().json()
    assert (await api.send(old)).json() == receipt
    value = await api.report(agent, case)
    window = value["summary"]["intervals"][0]
    window["tcp"] = copy.deepcopy(window["dns"])
    window["tcp"]["missing"] = {"denied": 1}
    assert (await api.send(value)).status_code == 422
    window["tcp"]["missing"] = {}
    window["load_failures"] = 1
    assert (await api.send(value)).status_code == 200
    view = (await api.http.get("cases/" + case, headers=agent)).json()
    assert len(view["reports"]) == 2
    assert old_hash in [bytes(row[0]) for row in api.query("SELECT fingerprint FROM receipts")]


async def test_remaining_grants_are_revocable_without_revealing_code(api):
    agent = await api.login()
    case = await api.case(agent)
    link = await api.issue(agent, case)
    replacement = await api.login()
    view = (await api.http.get("cases/" + case, headers=replacement)).json()
    assert view["grants"] == [{"id": link["id"], "expires": link["expires"]}]
    assert link["code"] not in str(view)
    assert (
        await api.http.delete("report-links/" + link["id"], headers=replacement)
    ).status_code == 204
    assert not (await api.http.get("cases/" + case, headers=agent)).json()["grants"]


async def test_optional_ruleset_is_linked_to_the_immutable_report(api):
    agent = await api.login()
    case = await api.case(agent)
    old = await api.report(agent, case)
    saved = (await api.send(old)).raise_for_status().json()
    assert (await api.send(old)).json() == saved
    new = await api.report(agent, case)
    new["summary"]["rules"] = "rules.v3"
    linked = (await api.send(new)).raise_for_status().json()
    assert (await api.send(new)).json() == linked
    detail = (await api.http.get("cases/" + case, headers=agent)).json()
    all_summaries = {r["id"]: r["summary"] for r in detail["reports"]}
    assert "rules" not in all_summaries[saved["id"]]
    assert all_summaries[linked["id"]]["rules"] == "rules.v3"
    new["summary"]["rules"] = "rules.v2"
    assert (await api.send(new)).status_code == 409
    new["summary"]["rules"] = "other"
    assert (await api.send(new)).status_code == 422
