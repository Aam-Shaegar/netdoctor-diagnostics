from copy import deepcopy
from uuid import UUID

import pytest
from pydantic import TypeAdapter, ValidationError

from common.site import Site
from server.domain import Receipt, TicketEvent
from server.partner import Endpoint, PartnerHTTP
from server.review import Plan
from server.schemas import LinkRequest, NewCase, OutcomeRequest
from server.service import Service
from server.transport.responses import OutcomeResult
from tests.live import serve
from tests.partner_fixture import Receiver
from tools.compatibility import differences
from tools.documentation import check, examples, target


def test_references_and_examples():
    counts = check()
    assert counts["internal"] and counts["external"] and counts["lab"]
    assert counts["json"] == 10
    (site,) = examples("docs/operations/company.md")
    assert Site.model_validate(site).organization == "north"
    new, link, receipt = examples("docs/api/sharing.md")
    NewCase.model_validate(new)
    LinkRequest.model_validate(link)
    assert TypeAdapter(Receipt).validate_python(receipt).status == "linked"
    action, answer = examples("docs/api/outcomes.md")
    assert OutcomeRequest.model_validate(action).decision == "escalate"
    assert OutcomeResult.model_validate(answer).status == "escalated"
    (example,) = examples("docs/ml/review.md")
    plan = Plan.model_validate(example)
    assert len(plan.rows) == 1 and plan.rows[0].advice_boundary_checked
    with pytest.raises(ValidationError):
        Plan.model_validate({**example, "rows": example["rows"] * 2})


def test_undocumented_files_fragments_and_old_addresses():
    tracked = {"docs/domain.md", "Cargo.toml"}
    anchors = {"docs/domain.md": {"разбор"}}

    def inspect(url):
        return target("README.md", url, tracked, anchors, {"/health/ready"})

    assert inspect("docs/domain.md#разбор") == "internal"
    assert inspect("Cargo.toml#L1-L2") == "internal"
    assert inspect("http://127.0.0.1:8710/health/ready") == "lab"
    for address in (
        "../outside",
        "docs/no.md",
        "Cargo.toml#L0",
        "docs/domain.md#нет",
        "http://127.0.0.1:8710/old",
        "http://example.org",
    ):
        with pytest.raises(ValueError):
            inspect(address)


def test_contract_check_detects_breaking_changes():
    previous = {
        "paths": {
            "/info": {
                "get": {"responses": {"200": {"description": "OK"}}, "security": [{"auth": []}]}
            }
        },
        "components": {
            "schemas": {
                "Row": {"properties": {"count": {"type": "integer"}}, "required": ["count"]}
            }
        },
    }
    candidate = deepcopy(previous)
    record = candidate["components"]["schemas"]["Row"]
    record["properties"]["note"] = {"type": "string"}
    assert not list(differences(previous, candidate))
    record["properties"]["count"]["type"] = "string"
    record["required"].append("note")
    operation = candidate["paths"]["/info"]["get"]
    del operation["security"]
    del operation["responses"]["200"]
    assert set(differences(previous, candidate)) == {
        "Row.count",
        "Row · обязательные поля",
        "GET /info · security",
        "GET /info · ответ 200",
    }
    del candidate["paths"]["/info"]
    assert "Удалён маршрут GET /info" in list(differences(previous, candidate))


def test_ticket_examples_over_http(tmp_path):
    ticket, event, result = examples("docs/integrations/tickets.md")
    assert event["schema"] == "ticket.v1" and NewCase.model_validate(ticket).line == event["line"]
    message = TypeAdapter(TicketEvent).validate_python(
        {k: v for k, v in event.items() if k != "schema"}
    )
    assert (
        message.reference == ticket["reference"]
        and message.hour_utc == int(message.occurred_at.timestamp()) // 3600
    )
    receiver = Receiver(tmp_path)
    with serve(receiver.app, 0) as port:
        sender = PartnerHTTP({"north": Endpoint(f"http://127.0.0.1:{port}", receiver.access)})
        assert sender.request("north", "POST", "events", message) == result
        sender.deliver("north", message)
        assert sender.exists("north", message.id, message.version)
        assert receiver.events() == [event]


@pytest.mark.anyio
async def test_requests_from_documentation(api):
    agent = await api.login()
    new, link, receipt = examples("docs/api/sharing.md")
    case = await api.http.post("cases", headers=agent, json=new)
    assert case.status_code == 201
    case_id = case.json()["id"]
    assert (await api.http.post("cases", headers=agent, json=new)).status_code == 409
    issue = await api.http.post("report-links", headers=agent, json={**link, "case_id": case_id})
    assert issue.status_code == 201
    payload = api.payload(issue.json()["code"])
    linked = await api.send(payload)
    assert linked.status_code == 200
    actual = TypeAdapter(Receipt).validate_python(linked.json())
    assert set(linked.json()) == set(receipt) and actual.status == receipt["status"]
    assert actual.expires_ms == int((api.now.timestamp() + 14 * 86400) * 1000)
    detail = (await api.http.get("cases/" + case_id, headers=agent)).json()
    assert detail["reports"][0]["summary"] == payload["summary"]
    action, answer = examples("docs/api/outcomes.md")
    result = await api.http.post(f"cases/{case_id}/outcomes", headers=agent, json=action)
    assert result.status_code == 201 and UUID(result.json()["id"]).version == 4
    assert result.json() == {**answer, "id": result.json()["id"]}


@pytest.mark.anyio
async def test_invalid_output_is_redacted(api, monkeypatch):
    agent = await api.login()
    case = await api.case(agent)
    marker = "unexpected-private-record"
    original = Service.detail

    def changed(service, token, case_id):
        return {**original(service, token, case_id), "excess": marker}

    monkeypatch.setattr(Service, "detail", changed)
    result = await api.http.get("cases/" + case, headers=agent)
    assert result.status_code == 500
    assert result.json() == {"error": "invalid_output"} and marker not in result.text
    assert result.headers["cache-control"] == "no-store"
