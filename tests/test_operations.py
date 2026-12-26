from datetime import timedelta

import pytest

from tests.test_accounting import impair

pytestmark = pytest.mark.anyio


async def settings(api, admin):
    reply = await api.http.get("settings", headers=admin)
    assert reply.status_code == 200
    assert "factor" not in reply.text and "credential" not in reply.text
    return reply.json()


def employee(config, login):
    return next(row for row in config["staff"] if row["login"] == login)


async def update(api, admin, staff, **changes):
    values = {name: staff[name] for name in ("role", "enabled", "nodes", "revision")}
    return await api.http.put("staff/" + staff["id"], json={**values, **changes}, headers=admin)


async def test_settings_operator_permissions_revocation_and_shortening(api):
    agent = await api.login()
    case = await api.case(agent)
    initial = await api.report(agent, case)
    assert (await api.send(initial)).status_code == 200
    admin = await api.login("admin", factor=True)
    view = await settings(api, admin)
    assert not view["configured"]
    assert (await api.http.get("settings", headers=agent)).status_code == 403
    original = view["policy"]
    for field in (
        {"grant_seconds": 29},
        {"report_days": 15},
        {"allowed_clients": []},
        {"nodes": ["alpha", "alpha"]},
    ):
        assert (
            await api.http.put("settings", headers=admin, json={**original, **field})
        ).status_code == 422
    assert (
        await api.http.put("settings", headers=admin, json={**original, "integration": True})
    ).status_code == 409
    updated = {**original, "grant_seconds": 45, "report_days": 1, "monthly_cap": 0}
    assert (await api.http.put("settings", json=updated, headers=admin)).json() == {"revision": 2}
    assert (await api.http.put("settings", json=updated, headers=admin)).status_code == 409
    assert api.query("SELECT expires_at-received_at FROM receipts") == [(timedelta(days=1),)]
    assert (await api.issue(agent, case))["expires"] == (
        api.now + timedelta(seconds=45)
    ).isoformat().replace("+00:00", "Z")
    api.now += timedelta(minutes=5)
    assert (
        await api.http.put("settings", json={**updated, "revision": 2}, headers=admin)
    ).status_code == 403
    assert (await settings(api, admin))["policy"]["report_days"] == 1


async def test_transfer_staff_and_race_boundaries(api):
    agent = await api.login()
    backup = await api.login("another")
    case = await api.case(agent)
    admin = await api.login("admin", factor=True)
    south = await api.login("admin", "south", True)
    own = await settings(api, admin)
    other = await settings(api, south)
    user = employee(own, "agent")
    assert (await update(api, admin, employee(own, "admin"), enabled=False)).status_code == 403
    assert (await update(api, admin, employee(other, "agent"), enabled=False)).status_code == 404
    assert (
        await update(api, admin, user, enabled=False, reassign_to=employee(other, "agent")["id"])
    ).status_code == 422
    assert (await api.http.get("cases/" + case, headers=agent)).status_code == 200
    result = await update(
        api, admin, user, enabled=False, reassign_to=employee(own, "another")["id"]
    )
    assert result.json() == {"revision": 2, "reassigned": 1}
    assert (await api.http.get("cases/" + case, headers=agent)).status_code == 401
    assert (await api.http.get("cases/" + case, headers=backup)).json()["case"]["version"] == 2
    assert (await api.http.post("sessions", json=api.credentials())).status_code == 401
    assert (await update(api, admin, user, enabled=True)).status_code == 409


async def test_incident_threshold_scope_and_restoration(api):
    agent = await api.login()
    engineer = await api.login("engineer")
    south = await api.login("engineer", "south")
    admin = await api.login("admin", factor=True)
    hour = int(api.now.timestamp()) // 3600
    identifiers = []

    async def current():
        reply = await api.http.get("incidents", headers=engineer)
        assert reply.status_code == 200
        assert "lab-line" not in reply.text and "reference" not in reply.text
        return reply.json()

    values = {"node": "alpha", "hour_utc": hour}
    assert not (await current())["clusters"]
    for i in range(3):
        case = await api.case(agent, "ticket-" + str(i), "lab-line-" + str(i))
        identifiers.append(case)
        body = await api.report(agent, case)
        impair(body)
        assert (await api.send(body)).status_code == 200
        if i < 2:
            assert not (await current())["clusters"]
            assert (
                await api.http.post("incidents", json=values, headers=engineer)
            ).status_code == 409
    assert (await current())["clusters"][0]["impaired"] == 3
    assert not (await api.http.get("incidents", headers=south)).json()["clusters"]
    assert (await api.http.post("incidents", json=values, headers=agent)).status_code == 403
    incident = (await api.http.post("incidents", json=values, headers=engineer)).json()
    assert incident["affected"] == 3 and incident["recovered"] == 0
    assert (await api.http.post("incidents", json=values, headers=engineer)).status_code == 409
    path = "incidents/" + incident["id"] + "/restore"
    assert (await api.http.post(path, json={"version": 1}, headers=south)).status_code == 404
    assert (await api.http.post(path, json={"version": 1}, headers=engineer)).status_code == 409
    api.now += timedelta(minutes=1)
    for case in identifiers:
        assert (await api.send(await api.report(agent, case))).status_code == 200
    assert (await current())["incidents"][0]["recovered"] == 3
    assert (await api.http.post(path, json={"version": 1}, headers=engineer)).status_code == 200
    assert (await api.http.post(path, json={"version": 1}, headers=engineer)).status_code == 409
    linked = (await api.http.get("cases/" + case, headers=agent)).json()["incidents"]
    assert linked[0]["id"] == incident["id"] and linked[0]["restored_at"]
    employee_row = employee(await settings(api, admin), "engineer")
    assert (await update(api, admin, employee_row, nodes=["beta"])).status_code == 200
    assert (await api.http.get("incidents", headers=engineer)).status_code == 401
    engineer = await api.login("engineer")
    assert (await current())["nodes"] == ["beta"] and not (await current())["incidents"]
    assert (await api.http.post("incidents", json=values, headers=engineer)).status_code == 403


async def test_instrument_failure_cannot_create_incident(api):
    agent = await api.login()
    engineer = await api.login("engineer")
    for number in range(3):
        case = await api.case(agent, "outage" + str(number), "line" + str(number))
        body = await api.report(agent, case)
        impair(body)
        body["summary"]["intervals"][0]["health"] = ["down", "unknown"]
        assert (await api.send(body)).status_code == 200
    view = (await api.http.get("incidents", headers=engineer)).json()
    assert view["clusters"][0]["instrument"] == 3 and view["clusters"][1]["unknown"] == 3
    for row in view["clusters"]:
        assert row["impaired"] == 0
        data = {"node": row["node"], "hour_utc": row["hour_utc"]}
        assert (await api.http.post("incidents", json=data, headers=engineer)).status_code == 409
    assert api.query("SELECT count(*) FROM incidents") == [(0,)]
