import asyncio
from datetime import timedelta

import psycopg
import pytest

pytestmark = pytest.mark.anyio


def event(version=1, decision="close", **settings):
    return {
        "version": version,
        "decision": decision,
        "line_result": "fault",
        "minutes": 7,
        **settings,
    }


async def apply(api, agent, case, **fields):
    return await api.http.post(f"cases/{case}/outcomes", headers=agent, json=event(**fields))


async def totals(api, supervisor, period=None):
    period = period or api.now.date().replace(day=1)
    result = await api.http.get("quality", headers=supervisor, params={"period": str(period)})
    assert result.status_code == 200
    return result.json()


def impair(body):
    window = body["summary"]["intervals"][0]
    for node in ("alpha", "beta"):
        window[node] = {**window[node], "missed": 1, "loss": 0.2}


async def pair(api, agent, case, allowed=True):
    initial = await api.report(agent, case, allowed)
    impair(initial)
    before = (await api.send(initial)).json()["id"]
    api.now += timedelta(seconds=30)
    followup = await api.report(agent, case, True)
    after = (await api.send(followup)).json()["id"]
    return initial, {
        "before_id": before,
        "after_id": after,
        "customer_confirmed": True,
        "evidence": "engineer",
        "resolution": "line_repaired",
    }


async def test_nd08_billing_same_line_other_device_and_cancel(api):
    with psycopg.connect(api.dsn) as conn:
        conn.execute(
            "UPDATE organizations SET monthly_cap=1,setup_minor=1000,line_minor=170 WHERE slug='north'"
        )
    agent = await api.login()
    supervisor = await api.login("supervisor", factor=True)
    main = await api.case(agent)
    first, second = [await api.report(agent, main) for _ in range(2)]
    results = await asyncio.gather(
        api.send(first), api.send(second), api.send(first), api.send(second)
    )
    assert len({r.json()["id"] for r in results}) == 2
    for i in range(2):
        repeated = await api.case(agent, "repeat-" + str(i))
        assert (await api.send(await api.report(agent, repeated))).status_code == 200
    bill = (await totals(api, supervisor))["invoice"]
    assert bill["services"] == 4 and bill["active"] == bill["billable"] == 1
    assert bill["total_minor"] == 1170
    assert (await apply(api, agent, main, decision="cancel")).status_code == 201
    bill = (await totals(api, supervisor))["invoice"]
    assert bill["active"] == 1 and bill["services"] == 2 and bill["cancellations"] == 2
    other = await api.case(agent, "other", "different-line")
    assert (await api.send(await api.report(agent, other))).status_code == 200
    bill = (await totals(api, supervisor))["invoice"]
    assert bill["active"] == 2 and bill["billable"] == 1
    assert (await apply(api, agent, other, decision="cancel")).status_code == 201
    assert (await totals(api, supervisor))["invoice"]["active"] == 1
    assert (
        await api.http.get("quality", params={"period": "2026-01-01"}, headers=agent)
    ).status_code == 403
    south = await api.login("supervisor", "south", True)
    assert (await totals(api, south))["invoice"]["active"] == 0


async def test_cost_freeze_month_boundary_and_repeat_denominator(api):
    api.now = api.now.replace(day=2, hour=12)
    with psycopg.connect(api.dsn) as conn:
        conn.execute(
            "UPDATE organizations SET minute_minor=50,visit_minor=5000,setup_minor=500,line_minor=127"
        )
    agent = await api.login()
    supervisor = await api.login("supervisor", factor=True)
    initial = await api.case(agent)
    assert (await api.send(await api.report(agent, initial))).status_code == 200
    closed = await apply(api, agent, initial, visit=True, install_minor=30, infrastructure_minor=10)
    assert closed.json()["verified"] is False
    totals_before = await totals(api, supervisor)
    row = totals_before["groups"][0]
    assert row["cost_per_solved"] == 5390 and row["repeat_rate"] is None
    assert row["unknown_rate"] == 1.0 and row["visits"] == 1
    with psycopg.connect(api.dsn) as conn:
        conn.execute("UPDATE organizations SET line_minor=420")
    api.now += timedelta(days=6)
    agent = await api.login()
    await api.case(agent, "repeat")
    api.now += timedelta(days=2)
    supervisor = await api.login("supervisor", factor=True)
    report = await totals(api, supervisor)
    assert report["groups"][0]["repeat_rate"] == 1 and report["groups"][0]["mature"] == 1
    assert report["invoice"]["total_minor"] == 627
    api.now += timedelta(days=31)
    agent = await api.login()
    supervisor = await api.login("supervisor", factor=True)
    other = await api.case(agent, "next")
    assert (await api.send(await api.report(agent, other))).status_code == 200
    bill = (await totals(api, supervisor))["invoice"]
    assert bill["active"] == 1 and bill["total_minor"] == 420 and bill["setup_minor"] == 0


async def test_case_versions_close_training_revoke_and_purge(api):
    agent = await api.login()
    case = await api.case(agent)
    updates = await asyncio.gather(
        *(apply(api, agent, case, decision="escalate") for _ in range(2))
    )
    assert sorted(r.status_code for r in updates) == [201, 409]
    initial, payload = await pair(api, agent, case)
    assert not api.query("SELECT id FROM label_evidence")
    reversed_ids = {**payload, "before_id": payload["after_id"], "after_id": payload["before_id"]}
    assert (await apply(api, agent, case, version=2, **reversed_ids)).status_code == 422
    result = (await apply(api, agent, case, version=2, **payload)).json()
    assert result["verified"] and result["label_allowed"] and result["version"] == 3
    assert result["status"] == "closed"
    assert len(api.query("SELECT id FROM label_evidence")) == 1
    detail = (await api.http.get("cases/" + case, headers=agent)).json()
    assert [r["decision"] for r in detail["events"]] == ["close", "escalate"]
    assert (await apply(api, agent, case, version=3)).status_code == 409
    assert (
        await api.http.post("report-links", json={"case_id": case}, headers=agent)
    ).status_code == 409
    revoke = {"Authorization": "Bearer " + initial["revoke_key"]}
    assert (
        await api.http.post("reports/" + payload["before_id"] + "/revoke", headers=revoke)
    ).status_code == 204
    assert not api.query("SELECT id FROM label_evidence")
    assert len(api.query("SELECT line FROM active_lines")) == 1


async def test_false_training_and_foreign_receipt(api):
    agent = await api.login()
    case = await api.case(agent)
    other = await api.case(agent, "another")
    _, payload = await pair(api, agent, case, False)
    assert (await apply(api, agent, other, **payload)).status_code == 404
    result = (await apply(api, agent, case, **payload)).json()
    assert result["verified"] and not result["label_allowed"]
    assert not api.query("SELECT id FROM label_evidence")
    assert not (
        await apply(
            api,
            agent,
            other,
            resolution="line_repaired",
            evidence="engineer",
            customer_confirmed=True,
        )
    ).json()["verified"]


async def test_pilot_fixed_per_line_and_version_policy(api):
    with psycopg.connect(api.dsn) as conn:
        conn.execute("UPDATE organizations SET pilot=true WHERE slug='north'")
    agent = await api.login()
    first = await api.case(agent)
    await api.case(agent, "again")
    assert len(api.query("SELECT DISTINCT arm FROM cases")) == 1
    assert len(api.query("SELECT line FROM pilot_assignments")) == 1
    arm = api.query("SELECT arm FROM cases LIMIT 1")[0][0]
    issue = await api.http.post("report-links", json={"case_id": first}, headers=agent)
    assert issue.status_code == (403 if arm == "usual" else 201)
    south = await api.login(org="south")
    example = await api.report(south, await api.case(south))
    result = await api.http.post(
        "reports", json=example, headers={"Idempotency-Key": example["key"], "X-ND-Client": "0.0.2"}
    )
    assert result.status_code == 410
    assert not api.query("SELECT line FROM active_lines")
    assert (await api.send(example)).status_code == 200


async def test_migrate_existing_receipt_without_double_service(database):
    import os
    from uuid import uuid4

    from server.database import migrate
    from tests.api_helpers import isolated

    with isolated(os.environ["ND_TEST_DATABASE_URL"], "002_cancellations.sql") as old:
        org, user, case, grant, receipt = [uuid4() for _ in range(5)]
        with psycopg.connect(old) as conn:
            conn.execute("INSERT INTO organizations(id,slug) VALUES(%s,'legacy')", (org,))
            conn.execute(
                "INSERT INTO staff(org,id,login,role,credential,factor) VALUES(%s,%s,'agent','agent',%s,%s)",
                (org, user, os.urandom(32), os.urandom(32)),
            )
            conn.execute(
                "INSERT INTO cases(org,id,owner_id,reference,line) VALUES(%s,%s,%s,'old','legacy')",
                (org, case, user),
            )
            conn.execute(
                "INSERT INTO grants(id,org,case_id,prefix,digest,consumed_at,expires_at) VALUES(%s,%s,%s,'legacy',%s,now(),now())",
                (grant, org, case, os.urandom(32)),
            )
            conn.execute(
                "INSERT INTO receipts(id,org,case_id,grant_id,session_id,operation,fingerprint,revoke_hash,received_at,expires_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,now(),now()+interval '1 day')",
                (receipt, org, case, grant, uuid4(), uuid4(), os.urandom(32), os.urandom(32)),
            )
        assert migrate(old)[0] == "003_cases.sql"
        assert not migrate(old)
        with psycopg.connect(old) as conn:
            assert conn.execute("SELECT org,line FROM active_lines").fetchall() == [(org, "legacy")]
            assert conn.execute("SELECT receipt_id FROM service_events").fetchall() == [(receipt,)]
