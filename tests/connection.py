import base64
import os
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
import pytest

from common.site import Site
from server.app import create
from tests.api_helpers import Harness, isolated, restricted
from tests.client import desktop
from tests.live import issue, record, serve
from tests.test_company import DEMO

ADDRESS = "http://127.0.0.1:8710"


def cabinet(api, org, writes):
    site = Site(
        format="site.v1",
        organization=org,
        service=ADDRESS,
        alpha="http://localhost:8711",
        beta="http://127.0.0.1:8712",
    )
    app = create(restricted(api.dsn), api.key, lambda: api.now, site=site)

    @app.middleware("http")
    async def capture(request, call_next):
        if request.method not in {"GET", "HEAD"}:
            writes.append(request.url.path)
        return await call_next(request)

    return serve(app, 8710)


def badge():
    pixels = bytearray()
    for y in range(96):
        for x in range(96):
            ink = 18 <= x < 78 and (x - 18) % 22 < 15 and 74 >= y >= 55 - 17 * ((x - 18) // 22)
            pixels.extend((255, 255, 255, 255) if ink else (25, 88, 187, 255))
    return base64.b64encode(pixels).decode()


def publish(http, api, org, name, revision=0):
    auth = http.post("sessions", json=api.credentials("admin", org, True)).raise_for_status().json()
    http.headers["Authorization"] = "Bearer " + auth["token"]
    http.put(
        "company",
        json={
            "revision": revision,
            "profile": {**DEMO, "name": name, "logo": badge(), "phone": "+7 (000) 000-00-00"},
        },
    ).raise_for_status()
    auth = http.post("sessions", json=api.credentials("agent", org)).raise_for_status().json()
    http.headers["Authorization"] = "Bearer " + auth["token"]


def main():
    with (
        tempfile.TemporaryDirectory() as folder,
        isolated(os.environ["ND_TEST_DATABASE_URL"]) as dsn,
        httpx.Client(base_url=ADDRESS + "/api/v1/", trust_env=False) as http,
    ):
        root = Path(folder)
        api = Harness(dsn, root)
        writes = []
        home = root / "resident"
        with psycopg.connect(dsn) as conn:
            conn.execute("UPDATE organizations SET report_days=2,grant_seconds=120")
        with cabinet(api, "north", writes), desktop(home) as call:
            assert not call("companies")["entries"]
            with pytest.raises(RuntimeError):
                call("inspect_company", address=ADDRESS)
            publish(http, api, "north", DEMO["name"])
            case = (
                http.post("cases", json={"reference": "contract", "line": "line-1"})
                .raise_for_status()
                .json()["id"]
            )
            original = call("replay")["session"]["id"]
            writes.clear()
            first = call("inspect_company", address=ADDRESS)
            assert first["compatible"] and not call("state")["company"]
            assert call("company_profile") is None
            with pytest.raises(RuntimeError):
                call("connect_company", proposal=str(uuid4()))
            with pytest.raises(RuntimeError):
                call("connect_company", proposal=first["proposal"])
            chosen = call("inspect_company", address=ADDRESS + "/")
            state = call("connect_company", proposal=chosen["proposal"])
            assert state["company"]["name"] == DEMO["name"] and state["lab"]
            current = call("company_profile")
            assert current == chosen["company"] and current["profile"] == {
                **DEMO,
                "logo": badge(),
                "phone": "+7 (000) 000-00-00",
            }
            assert current["installation"] == state["company"]["installation"]
            assert current["revision"] == state["company"]["revision"]
            assert not state["company"].keys() & {
                "greeting",
                "support_url",
                "phone",
                "hours",
                "logo",
            }
            north = call("companies")["selected"]
            assert not call("history")
            with pytest.raises(RuntimeError):
                call("open", id=original)
            p = record(call)
            assert not writes
            assert (
                p["report_days"] == 2 and p["grant_seconds"] == 120 and p["company"] == DEMO["name"]
            )
            link = issue(http, case)
            transfer = call("share", preview=p["preview"], code=link, support=True, training=False)
            assert transfer["state"] == "linked"
            assert transfer["deadline_ms"] - transfer["created_ms"] == 120_000
            assert (
                writes[-1] == "/api/v1/companies/" + chosen["company"]["installation"] + "/reports"
            )
            assert call("withdraw", id=transfer["id"], erase=False)["state"] == "revoked"
            assert writes[-1].startswith(
                "/api/v1/companies/" + current["installation"] + "/reports/"
            )
            assert writes[-1].endswith("/revoke")
            assert api.query("SELECT training FROM report_bodies") == [(False,)]
            assert not http.get("cases/" + case).raise_for_status().json()["reports"]
            assert call("withdraw", id=transfer["id"], erase=True)["state"] == "erased"
            assert not api.query("SELECT receipt_id FROM report_bodies")
            p = record(call)
            stale = issue(http, case)
            subprocess.run(
                ["node", "tests/desktop.mjs"],
                check=True,
                env={**os.environ, "ND_COMPANY_TEST": ADDRESS, "ND_TEST_LINK": issue(http, case)},
            )
        with desktop(home) as call:
            assert call("companies")["selected"] == north and len(call("history")) == 2
            assert call("company_profile") == current
            call("select_company", id=None)
            assert call("company_profile") is None
            assert call("history")[0]["id"] == original and not call("transfers")
            with pytest.raises(RuntimeError):
                call("forget_company", id=north)
            call("select_company", id=north)
            report = call("preview", id=p["summary"]["session"])
            queued = call(
                "share", preview=report["preview"], code=stale, support=True, training=False
            )
            assert queued["state"] == "queued"
            with pytest.raises(RuntimeError):
                call("select_company", id=None)
            with cabinet(api, "south", writes):
                publish(http, api, "south", "Южная связь")
                writes.clear()
                second = record(call)
                with pytest.raises(RuntimeError):
                    call(
                        "share", preview=second["preview"], code=stale, support=True, training=False
                    )
                assert not writes
                assert any(item["state"] == "unconfirmed" for item in call("transfers"))
            with cabinet(api, "north", writes):
                for item in call("transfers"):
                    if item["state"] in {"queued", "unconfirmed"}:
                        assert call("withdraw", id=item["id"], erase=True)["state"] == "erased"
                        assert writes[-1] == (
                            "/api/v1/companies/"
                            + current["installation"]
                            + "/report-operations/"
                            + item["id"]
                        )
            with cabinet(api, "south", writes):
                selected = call("inspect_company", address=ADDRESS)
                call("connect_company", proposal=selected["proposal"])
                assert not call("history") and not call("transfers")
                south = call("companies")["selected"]
                assert south != north
                assert len(call("companies")["entries"]) == 2
            call("select_company", id=north)
            assert len(call("history")) == 3
            call("forget_company", id=south)
            assert list(call("companies")["entries"]) == [north]
        index = home / "companies" / "index.json"
        index.write_text("{", encoding="utf-8")
        with desktop(home) as call:
            assert call("state")["directory_error"]
            assert call("replay")["session"]["synthetic"]
            with pytest.raises(RuntimeError):
                call("select_company", id=None)
            assert index.read_text() == "{"
        print(
            "Подключения OK · две организации, смена владельца адреса, очередь, доступ офлайн и повреждённый каталог"
        )


if __name__ == "__main__":
    main()
