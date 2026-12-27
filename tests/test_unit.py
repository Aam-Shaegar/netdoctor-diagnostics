import asyncio
from datetime import timedelta

import psycopg
import pytest

from tests.api_helpers import restricted


def choose(code="NDT", digits=2):
    return {
        "revision": 1,
        "code": code,
        "digits": digits,
        "minor_per_unit": 10**digits,
        "all_periods": True,
    }


async def unit(api, user, expected=200):
    response = await api.http.get("accounting/unit", headers=user)
    assert response.status_code == expected
    return response.json().get("unit")


async def declare(api, user, fields, expected=200):
    response = await api.http.put("accounting/unit", headers=user, json=fields)
    assert response.status_code == expected
    return response.json().get("unit")


@pytest.mark.anyio
async def test_units_do_not_recalculate_an_invoice_or_change_another_organization(api):
    agent = await api.login()
    admin = await api.login("admin", factor=True)
    supervisor = await api.login("supervisor", factor=True)
    engineer = await api.login("engineer")
    other = await api.login("admin", "south", factor=True)
    await unit(api, {}, 401)
    await unit(api, engineer, 403)
    assert await unit(api, agent) is None
    for actor in (agent, engineer, supervisor):
        await declare(api, actor, choose(), 403)
    with psycopg.connect(api.dsn) as conn:
        conn.execute("UPDATE organizations SET line_minor=5678,setup_minor=3 WHERE slug='north'")
    case = await api.case(agent)
    (await api.send(await api.report(agent, case))).raise_for_status()

    async def invoice():
        statement = await api.http.get(
            "quality/monthly", headers=supervisor, params={"period": api.now.date().replace(day=1)}
        )
        return statement.raise_for_status().json()["invoice"]

    first = await invoice()
    assert first["total_minor_exact"] == "5681"
    result = await declare(api, admin, choose())
    assert result["code"] == "NDT" and result["digits"] == 2
    assert (await declare(api, admin, choose())) == result
    for actor in (admin, agent, supervisor):
        assert await unit(api, actor) == result
    assert await unit(api, other) is None
    other_unit = await declare(api, other, choose("ABC", 0))
    assert other_unit["digits"] == 0 and other_unit["code"] == "ABC"
    assert api.query("SELECT revision FROM organizations ORDER BY slug") == [(2,), (2,)]
    assert await invoice() == first
    await declare(api, admin, choose("ABC", 0), 409)
    await declare(api, admin, choose("NDT", 3), 409)
    assert await unit(api, admin) == result
    journal = await api.http.post("team/activity", headers=admin, json={"category": "settings"})
    assert [row["kind"] for row in journal.json()["events"]] == ["accounting.unit"]
    assert api.query("SELECT count(*) FROM accounting_units") == [(2,)]


@pytest.mark.anyio
async def test_bad_units_and_expired_confirmation_are_rejected(api):
    admin = await api.login("admin", factor=True)
    for extra in (
        {"code": "TRY;"},
        {"code": "=AA"},
        {"code": "ßCD"},
        {"code": "Ndt"},
        {"code": "NDT\n"},
        {"digits": True},
        {"digits": -1},
        {"digits": 5},
        {"digits": 1.0},
        {"all_periods": False},
        {"all_periods": "true"},
        {"minor_per_unit": 10},
        {"minor_per_unit": "100"},
        {"org": "south"},
    ):
        await declare(api, admin, choose() | extra, 422)
    stale = await declare(api, admin, choose() | {"revision": 7}, 409)
    assert stale is None and await unit(api, admin) is None
    assert not api.query("SELECT seq FROM audit_events WHERE kind='accounting.unit'")
    api.now += timedelta(minutes=6)
    await declare(api, admin, choose(), 403)
    assert await unit(api, admin) is None


@pytest.mark.anyio
async def test_parallel_selection_and_restricted_permissions(api):
    admin = await api.login("admin", factor=True)
    responses = await asyncio.gather(
        *[
            api.http.put("accounting/unit", headers=admin, json=choose(code, digits))
            for code, digits in [("NDT", 2), ("AAA", 4)]
        ]
    )
    assert sorted(result.status_code for result in responses) == [200, 409]
    winner = next(result for result in responses if result.status_code == 200).json()["unit"]
    assert await unit(api, admin) == winner
    with psycopg.connect(restricted(api.dsn)) as conn:
        if conn.execute("SELECT current_user").fetchone()[0] == "nd_api":
            assert not conn.execute("SELECT * FROM accounting_units").fetchall()
            org = api.query("SELECT id FROM organizations WHERE slug='north'")[0][0]
            other = api.query("SELECT id FROM organizations WHERE slug='south'")[0][0]
            conn.execute("SELECT set_config('netdoctor.org',%s,true)", (str(org),))
            assert conn.execute("SELECT DISTINCT org FROM accounting_units").fetchall() == [(org,)]
            for sql, args in (
                ("UPDATE accounting_units SET digits=4", ()),
                ("DELETE FROM accounting_units", ()),
                ("INSERT INTO accounting_units(org,code,digits) VALUES(%s,'NDT',0)", (other,)),
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                    conn.execute(sql, args)
