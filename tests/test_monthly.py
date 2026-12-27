from datetime import datetime, timedelta

import psycopg
import pytest

from server.database import migrate
from server.domain import charge
from server.transport.responses import MonthlyInvoice
from tests.api_helpers import Harness, isolated


def test_exact_minor_values_survive_the_json_contract():
    claim = charge(
        {
            "active": 10_000_001,
            "services": 10_000_003,
            "cancellations": 0,
            "cap": 10_000_000,
            "line_minor": 1_000_000_000,
            "setup_minor": 1,
        }
    )
    row = MonthlyInvoice.model_validate({**claim, "frozen": True}).model_dump(mode="json")
    assert row["total_minor_exact"] == "10000000000000001"
    assert int(float(row["total_minor"])) != row["total_minor"]


@pytest.mark.anyio
async def test_month_window_upper_limit_and_december(api):
    user = await api.login("supervisor", factor=True)
    for invalid in ("2026-03-02", "9999-12-01"):
        result = await api.http.get("quality/monthly", headers=user, params={"period": invalid})
        assert result.status_code == 422
    december = await api.http.get("quality/monthly", headers=user, params={"period": "2099-12-01"})
    body = december.raise_for_status().json()
    assert body["period"] == "2099-12-01" and body["groups"] == []
    assert body["invoice"]["total_minor_exact"] == "0"
    assert not body["invoice"]["frozen"]
    assert datetime.fromisoformat(body["as_of"]) == api.now


@pytest.mark.anyio
async def test_cost_breakdown_multiple_visits_and_monthly_cases(api):
    api.now = api.now.replace(day=2, hour=12)
    with psycopg.connect(api.dsn) as conn:
        conn.execute(
            "UPDATE organizations SET minute_minor=10,visit_minor=5000,setup_minor=1000,line_minor=170 WHERE slug='north'"
        )
    agent = await api.login()
    case = await api.case(agent)
    (await api.send(await api.report(agent, case))).raise_for_status()
    for version, decision in enumerate(("note", "close"), 1):
        payload = {
            "decision": decision,
            "version": version,
            "minutes": 7,
            "visit": True,
            "infrastructure_minor": 10,
            "install_minor": 30,
            "line_result": "normal",
        }
        (
            await api.http.post(f"cases/{case}/outcomes", headers=agent, json=payload)
        ).raise_for_status()
    await api.case(agent, "second", "other-line")
    manager = await api.login("supervisor", factor=True)
    period = api.now.date().replace(day=1)
    response = await api.http.get(
        "quality/monthly", headers=manager, params={"period": str(period)}
    )
    payload = response.raise_for_status().json()
    denied = await api.http.get("quality/monthly", headers=agent, params={"period": str(period)})
    assert denied.status_code == 403
    original = (
        (await api.http.get("quality", headers=manager, params={"period": str(period)}))
        .raise_for_status()
        .json()
    )
    assert "as_of" not in original and "total_minor_exact" not in original["invoice"]
    assert original["groups"][0]["cost_minor"] == 10_220
    assert "minutes" not in original["groups"][0]
    (row,) = payload["groups"]
    assert row["cases"] == 2 and row["solved"] == 1 and row["zero_cost"] == 1
    assert row["visit_count"] == 2 and row["visits"] == 1
    assert row["minutes"] == 14 and row["infrastructure_minor_exact"] == "20"
    assert row["install_minor_exact"] == "60" and row["cost_minor_exact"] == "10220"
    assert row["cost_per_solved"] == 10220
    assert payload["invoice"]["total_minor_exact"] == "1170" and payload["invoice"]["frozen"]
    assert "other-line" not in response.text and str(case) not in response.text
    api.now += timedelta(days=32)
    new_agent = await api.login()
    await api.case(new_agent, "later", "other-line")
    viewer = await api.login("supervisor", factor=True)
    next_period = api.now.date().replace(day=1)
    later = await api.http.get(
        "quality/monthly", headers=viewer, params={"period": str(next_period)}
    )
    (group,) = later.raise_for_status().json()["groups"]
    assert group["cost_minor_exact"] == "0" and group["cases"] == 1
    assert group["cost_per_solved"] is None and group["zero_cost"] == 1


def test_monthly_indexes_can_be_applied_to_an_existing_company(database, tmp_path):
    with isolated(database, through="011_client.sql") as old:
        legacy = Harness(old, tmp_path)
        before = legacy.query(
            "SELECT id,slug,monthly_cap,line_minor FROM organizations ORDER BY id"
        )
        assert migrate(old, through="012_monthly.sql") == ["012_monthly.sql"]
        assert not migrate(old, through="012_monthly.sql")
        assert (
            legacy.query("SELECT id,slug,monthly_cap,line_minor FROM organizations ORDER BY id")
            == before
        )
        names = legacy.query(
            "SELECT indexname FROM pg_indexes WHERE schemaname=current_schema() AND indexname IN ('case_month','observation_case','service_period')"
        )
        assert len(names) == 3
