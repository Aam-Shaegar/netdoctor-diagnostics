import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest

from server.repository.operations import OperationsQueries
from tests.test_company import DEMO
from tests.test_unit import choose, declare

ROUTE = "company/template"
SCOPE = ("installation", "organization", "profile_revision", "policy_revision")


async def snapshot(api, user):
    reply = await api.http.get(ROUTE, headers=user)
    return reply.raise_for_status().json()


def proposal(current, **terms):
    return {
        **{k: current[k] for k in SCOPE},
        "confirm_shorter_retention": False,
        "template": {
            "format": "setup.v1",
            "profile": DEMO,
            "terms": {**current["terms"], **terms},
            "unit": current["unit"],
        },
    }


@pytest.mark.anyio
async def test_template_is_explicit_scoped_and_atomic(api, monkeypatch):
    north = await api.login("admin", factor=True)
    south = await api.login("admin", "south", factor=True)
    agent = await api.login()
    delivered = await api.report(agent, await api.case(agent))
    (await api.send(delivered)).raise_for_status()
    current = await snapshot(api, north)
    other = await snapshot(api, south)
    assert current["profile"] is None and current["unit"] is None
    assert (await api.http.get(ROUTE, headers=agent)).status_code == 403
    original = (await api.http.get("settings", headers=north)).json()["policy"]
    draft = proposal(current, report_days=2, line_minor=130, grant_seconds=60)
    checked = await api.http.post(ROUTE + "/preview", headers=north, json=draft["template"])
    assert checked.raise_for_status().json() == draft["template"]
    assert (
        await api.http.post(ROUTE + "/preview", headers=agent, json=draft["template"])
    ).status_code == 403
    assert (await api.http.put(ROUTE, headers=agent, json=draft)).status_code == 403
    assert (await api.http.put(ROUTE, headers=north, json=draft)).status_code == 422
    draft["confirm_shorter_retention"] = True
    assert (await api.http.put(ROUTE, headers=south, json=draft)).status_code == 409
    for wrong in (
        {"organization": "south"},
        {"installation": str(uuid4())},
        {"profile_revision": 1},
        {"policy_revision": 30},
    ):
        assert (
            await api.http.put(ROUTE, headers=north, json={**draft, **wrong})
        ).status_code == 409
    assert await snapshot(api, north) == current
    with monkeypatch.context() as faults:
        faults.setattr(OperationsQueries, "change_policy", lambda *args: False)
        assert (await api.http.put(ROUTE, headers=north, json=draft)).status_code == 409
    assert await snapshot(api, north) == current
    assert not api.query(
        "SELECT 1 FROM audit_events WHERE kind IN ('policy.updated','company.updated')"
    )
    updated = (await api.http.put(ROUTE, headers=north, json=draft)).raise_for_status().json()
    assert updated["profile"] == DEMO and updated["terms"] == draft["template"]["terms"]
    assert updated["profile_revision"] == 1 and updated["policy_revision"] == 2
    assert api.query("SELECT expires_at-received_at FROM receipts") == [(timedelta(days=2),)]
    after = (await api.http.get("settings", headers=north)).json()["policy"]
    assert after == {**original, **updated["terms"], "revision": 2}
    assert (await api.http.put(ROUTE, headers=north, json=draft)).status_code == 409
    assert (await api.http.put(ROUTE, headers=north, json=proposal(updated))).json() == updated
    assert api.query(
        "SELECT kind FROM audit_events WHERE kind IN ('policy.updated','company.updated') ORDER BY kind"
    ) == [("company.updated",), ("policy.updated",)]
    assert await snapshot(api, south) == other
    api.now += timedelta(minutes=5)
    assert (
        await api.http.put(ROUTE, headers=north, json=proposal(updated, report_days=10))
    ).status_code == 403


@pytest.mark.anyio
async def test_template_refuses_private_fields_and_unit_changes(api):
    user = await api.login("admin", factor=True)
    current = await snapshot(api, user)
    draft = proposal(current)
    template = draft["template"]
    for change in (
        {"format": "setup.v2"},
        {"access": {}},
        {"profile": {**DEMO, "support_url": "file:///home"}},
        {"profile": {**DEMO, "credential": "invalid"}},
        {"unit": {"code": "NDT", "digits": 10}},
        {"terms": {**template["terms"], "monthly_cap": True}},
        {"terms": {**template["terms"], "grant_seconds": 10}},
        *(
            {"terms": {**template["terms"], key: value}}
            for key, value in (
                ("pilot", True),
                ("integration", True),
                ("allowed_clients", ["1.0.0"]),
                ("nodes", []),
                ("require_otp", False),
            )
        ),
    ):
        response = await api.http.put(
            ROUTE, headers=user, json={**draft, "template": {**template, **change}}
        )
        assert response.status_code == 422
    assert await snapshot(api, user) == current
    await declare(api, user, choose())
    locked = await snapshot(api, user)
    assert locked["unit"] == {"code": "NDT", "digits": 2}
    item = proposal(locked, setup_minor=100)
    for mismatch in (None, {"code": "ABC", "digits": 2}, {"code": "NDT", "digits": 0}):
        changed = {**item, "template": {**item["template"], "unit": mismatch}}
        assert (await api.http.put(ROUTE, headers=user, json=changed)).status_code == 409
    assert (await api.http.put(ROUTE, headers=user, json=item)).status_code == 200
    assert (await snapshot(api, user))["unit"] == locked["unit"]


@pytest.mark.anyio
async def test_racing_templates_cannot_mix_prices_and_profiles(api):
    user = await api.login("admin", factor=True)
    current = await snapshot(api, user)

    async def write(amount):
        payload = proposal(current, visit_minor=amount)
        payload["template"]["profile"] = {**DEMO, "name": f"Группа {amount}"}
        return await api.http.put(ROUTE, headers=user, json=payload)

    answers = await asyncio.gather(write(230), write(720))
    assert sorted(x.status_code for x in answers) == [200, 409]
    result = await snapshot(api, user)
    assert result["profile"]["name"] == "Группа " + str(result["terms"]["visit_minor"])
    assert result["policy_revision"] == 2 and result["profile_revision"] == 1
