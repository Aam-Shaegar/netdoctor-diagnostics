from datetime import timedelta
from uuid import uuid4

import psycopg
import pytest

from tests.api_helpers import restricted


async def activity(api, headers, expected=200, **filters):
    result = await api.http.post("team/activity", headers=headers, json=filters)
    assert result.status_code == expected
    return result.json()


def person(api, login, organization="north"):
    return api.query(
        "SELECT s.id FROM staff s JOIN organizations o ON o.id=s.org WHERE s.login=%s AND o.slug=%s",
        (login, organization),
    )[0][0]


def session_path(user):
    return f"team/{user}/sessions"


@pytest.mark.anyio
async def test_allowed_activity_has_no_reports_secrets_or_other_company(api):
    agent = await api.login()
    admin = await api.login("admin", factor=True)
    await api.login("engineer", "south")
    await activity(api, agent, 403)
    await activity(api, {}, 401)
    await activity(api, admin, 422, login="Invalid!")
    await activity(api, admin, 422, category="cases")
    await activity(api, admin, 422, interval="years")
    await activity(api, admin, 422, org="south")
    case = await api.case(agent)
    grant = await api.issue(agent, case)
    data = await activity(api, admin)
    assert {row["login"] for row in data["accounts"]} == {"admin", "agent"}
    assert sorted(row["others"] for row in data["accounts"]) == [0, 1]
    assert data["next"] is None
    assert {e["kind"] for e in data["events"]} == {
        "organization.created",
        "staff.created",
        "session.created",
    }
    assert {e["category"] for e in data["events"]} == {"people", "operation", "sessions"}
    assert [row["author"] for row in data["events"] if row["kind"] == "session.created"] == [
        "admin",
        "agent",
    ]
    assert all(
        set(row) == {"at", "category", "kind", "author", "subject"} for row in data["events"]
    )
    for value in (
        case,
        grant["code"],
        agent["Authorization"][7:],
        admin["Authorization"][7:],
        "south",
    ):
        assert value not in str(data)
    scoped = await activity(api, admin, category="sessions", login="agent")
    assert len(scoped["events"]) == len(scoped["accounts"]) == 1
    assert scoped["accounts"][0]["login"] == "agent"
    assert not (await activity(api, admin, login="unlisted"))["events"]


@pytest.mark.anyio
async def test_cursor_order_same_time_isolation_expiry_and_filter_binding(api):
    admin = await api.login("admin", factor=True)
    south = await api.login("admin", "south", factor=True)
    api.query(
        """
        INSERT INTO audit_events(org,kind,object_id,at)
        SELECT o.id,CASE WHEN n%%2=0 THEN 'company.updated' ELSE 'policy.updated' END,o.id,%s
        FROM organizations o CROSS JOIN generate_series(1,51) n WHERE o.slug='north'
        RETURNING seq
        """,
        (api.now,),
    )
    first = await activity(api, admin, category="settings")
    key = first["next"]
    assert len(first["events"]) == 25 and key
    assert not (await activity(api, south, category="settings"))["events"]
    for request in (
        {"cursor": key, "category": "settings", "interval": "day"},
        {"cursor": key, "category": "sessions"},
        {"cursor": key, "category": "settings", "login": "admin"},
        {"cursor": key[:21] + ("A" if key[21] != "A" else "B") + key[22:], "category": "settings"},
    ):
        result = await activity(api, admin, 409, **request)
        assert result["error"] == "stale_activity_page"
    await activity(api, south, 409, category="settings", cursor=key)
    api.now += timedelta(seconds=45)
    again = await api.login("admin", factor=True)
    await activity(api, again, 409, category="settings", cursor=key)
    second = await activity(api, admin, category="settings", cursor=key)
    assert not second["accounts"] and len(second["events"]) == 25
    third = await activity(api, admin, category="settings", cursor=second["next"])
    assert third["next"] is None and len(third["events"]) == 1
    assert first["since"] == second["since"] == third["since"]
    assert [e["kind"] for page in [first, second, third] for e in page["events"]] == [
        "policy.updated",
        "company.updated",
    ] * 25 + ["policy.updated"]
    api.now += timedelta(minutes=10)
    await activity(api, admin, 409, category="settings", cursor=key)


@pytest.mark.anyio
async def test_disconnect_ends_only_selected_other_sessions(api):
    old = await api.login("admin", factor=True)
    agent = await api.login()
    second = await api.login()
    foreign = await api.login(org="south")
    api.now += timedelta(seconds=40)
    admin = await api.login("admin", factor=True)
    target = person(api, "agent")
    for headers, user, expected in [
        (agent, target, 403),
        (admin, uuid4(), 404),
        (admin, person(api, "agent", "south"), 404),
    ]:
        assert (await api.http.delete(session_path(user), headers=headers)).status_code == expected
    for user, count in [(target, 2), (target, 0), (person(api, "admin"), 1)]:
        result = await api.http.delete(session_path(user), headers=admin)
        assert result.status_code == 200 and result.json() == {"revoked": count}
    for stale in (old, agent, second):
        await activity(api, stale, 401)
    assert (await api.http.get("cases", headers=foreign)).status_code == 200
    output = await activity(api, admin, category="sessions")
    assert len(output["accounts"]) == 1 and output["accounts"][0]["others"] == 0
    assert [
        item["subject"] for item in output["events"] if item["kind"] == "staff.disconnected"
    ] == ["admin", "agent"]
    await api.login()
    api.now += timedelta(minutes=6)
    assert (await api.http.delete(session_path(target), headers=admin)).status_code == 403
    assert len((await activity(api, admin))["accounts"]) == 2


@pytest.mark.anyio
async def test_view_tenant_and_sql_permissions(api):
    await api.login()
    with psycopg.connect(restricted(api.dsn)) as conn:
        assert not conn.execute("SELECT org FROM account_activity").fetchall()
        org = api.query("SELECT id FROM organizations WHERE slug='north'")[0][0]
        conn.execute("SELECT set_config('netdoctor.org',%s,true)", (str(org),))
        assert conn.execute("SELECT DISTINCT org FROM account_activity").fetchall() == [(org,)]
        if conn.execute("SELECT current_user").fetchone()[0] == "nd_api":
            assert conn.execute(
                "SELECT has_table_privilege('account_activity','INSERT,UPDATE,DELETE')"
            ).fetchone() == (False,)
            for query in (
                "SELECT * FROM audit_events",
                "UPDATE audit_events SET kind='case.read'",
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                    conn.execute(query)
