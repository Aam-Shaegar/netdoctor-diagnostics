import secrets
from datetime import timedelta

import httpx
import pytest

from server.app import create
from server.database import Database
from server.partner import Endpoint, PartnerHTTP
from server.service.dispatch import Dispatcher
from tests.api_helpers import Harness, restricted
from tests.live import serve
from tests.partner_fixture import Receiver


def test_reject_unsafe_partner_configuration():
    for value in (
        "http://untrusted.invalid",
        "https://user@localhost",
        "https://example.org/forward",
        "https://example.org?x=y",
    ):
        with pytest.raises(ValueError):
            Endpoint(value, secrets.token_urlsafe(32))


def test_import_order_recovery_and_reconcile(tmp_path, database):
    api = Harness(database, tmp_path)
    receiver = Receiver(tmp_path)
    db = Database(restricted(database, "nd_delivery"))
    db.start()
    try:
        with serve(receiver.app, 0) as port:
            config = receiver.configure(database, port)
            worker = Dispatcher(db, PartnerHTTP.load(config), lambda: api.now)
            app = create(restricted(database), api.key, lambda: api.now, config)
            with (
                serve(app, 0) as server,
                httpx.Client(
                    base_url=f"http://127.0.0.1:{server}/api/v1/", trust_env=False
                ) as http,
            ):

                def auth(login, org="north"):
                    session = (
                        http.post("sessions", json=api.credentials(login, org, login == "admin"))
                        .raise_for_status()
                        .json()
                    )
                    return {"Authorization": "Bearer " + session["token"]}

                agent = auth("agent")
                admin = auth("admin")
                south = auth("agent", "south")
                route = "integration/import"
                assert http.post(route, headers=south, json={"reference": "A"}).status_code == 409
                assert (
                    http.post(route, headers=agent, json={"reference": "missing"}).status_code
                    == 404
                )
                case = (
                    http.post(route, headers=agent, json={"reference": "A"})
                    .raise_for_status()
                    .json()
                )
                assert case["line"] == "lab-line"
                assert http.post(route, headers=agent, json={"reference": "A"}).status_code == 409
                assert http.get("integration", headers=agent).status_code == 403
                assert http.get("integration", headers=admin).json()["pending"] == 1
                with db.transaction() as tx:
                    org = tx.integration_org("north")
                    crash = tx.lease(org, api.now, api.now + timedelta(seconds=30))
                    assert crash
                assert worker.step("north") == "idle"
                api.now += timedelta(seconds=31)
                receiver.fail = "lost"
                assert worker.step("north") == "waiting"
                with db.transaction() as tx:
                    tx.integration_org("north")
                    assert not tx.finish_job(org, crash, api.now, None, False)
                receiver.fail = ""
                assert worker.step("north") == "idle"
                api.now += timedelta(seconds=5)
                assert worker.step("north") == "delivered"
                assert receiver.calls == 2 and len(receiver.events()) == 1
                receiver.missing(receiver.events()[0]["id"])
                assert worker.reconcile("north", api.now - timedelta(days=1)) == {
                    "checked": 1,
                    "missing": 1,
                }
                assert worker.step("north") == "delivered"
                link = http.post("report-links", headers=agent, json={"case_id": case["id"]}).json()
                payload = api.payload(link["code"])
                headers = {"Idempotency-Key": payload["key"], "X-ND-Client": "0.1.0"}
                for _ in range(2):
                    assert http.post("reports", headers=headers, json=payload).status_code == 200
                value = {
                    "decision": "close",
                    "version": 1,
                    "line_result": "normal",
                    "minutes": 3,
                    "resolution": "device_updated",
                }
                assert (
                    http.post(
                        "cases/" + case["id"] + "/outcomes", headers=agent, json=value
                    ).status_code
                    == 201
                )
                receiver.fail = "wrong"
                assert worker.step("north") == "failed"
                assert worker.step("north") == "idle"
                state = http.get("integration", headers=admin).json()
                assert state["pending"] == 2 and state["failed"] == 1
                retry = "integration/" + state["failures"][0]["id"] + "/retry"
                assert http.post(retry, headers=agent).status_code == 403
                assert http.post(retry, headers=admin).status_code == 204
                receiver.fail = ""
                assert [worker.step("north") for _ in range(3)] == [
                    "delivered",
                    "delivered",
                    "idle",
                ]
                assert worker.step("south") == "disabled"
                items = receiver.events()
                assert [x["kind"] for x in items] == ["created", "linked", "close"]
                assert [x["version"] for x in items] == [1, 2, 3]
                assert items[-1]["resolution"] is None
                assert items[1]["hour_utc"] == payload["summary"]["hour_utc"]
                assert worker.reconcile("north", api.now - timedelta(days=1)) == {
                    "checked": 3,
                    "missing": 0,
                }
    finally:
        db.close()
