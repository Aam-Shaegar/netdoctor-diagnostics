import argparse
import json
import time
from pathlib import Path
from uuid import uuid4

import httpx

from common.files import private, secret
from tests.client import desktop
from tests.live import issue, record

ORIGIN = "http://127.0.0.1:8710"


def points(client):
    for port in (8711, 8712):
        for _ in range(50):
            res = client.head(f"http://127.0.0.1:{port}/v1/ping")
            health = [res.headers.get("x-nd-" + name) for name in ("alpha", "beta")]
            if health == ["up", "up"]:
                break
            time.sleep(0.5)
        assert res.status_code == 204 and health == ["up", "up"]


def check(root: Path, restart: bool):
    credentials = json.loads(secret(root / "private/staff.json"))["agent"]
    assert credentials["organization"] == "lab"
    snapshot = root / "private/receipt.json"
    with httpx.Client(base_url=ORIGIN + "/api/v1/", timeout=6, trust_env=False) as http:
        assert http.get(ORIGIN + "/health/ready").is_success
        for layout in ("portal", "install"):
            for resource in ("", "app.js", "app.css"):
                assert http.get(ORIGIN + "/" + layout + "/" + resource).is_success
        site = http.get(ORIGIN + "/install/company.json").raise_for_status().json()["site"]
        assert site["service"] == ORIGIN and site["organization"] == "lab"
        assert http.get(ORIGIN + "/install/info.json").json()["point"] == site["alpha"]
        points(http)
        assert http.get(ORIGIN + "/internal/metrics").status_code == 404
        key = secret(root / "keys/metrics").decode()
        health = (
            http.get(ORIGIN + "/internal/metrics", headers={"Authorization": "Bearer " + key})
            .raise_for_status()
            .text
        )
        assert "netdoctor_worker_last_success_seconds 0.0" not in health
        login = {field: credentials[field] for field in ("organization", "login", "credential")}
        auth = http.post("sessions", json=login).raise_for_status().json()
        http.headers["Authorization"] = "Bearer " + auth["token"]
        profile = root / "private/check"
        if not restart:
            if snapshot.exists() or profile.exists():
                raise ValueError("Создайте новый стенд для первичной проверки")
            case = (
                http.post("cases", json={"reference": "LAB-" + uuid4().hex, "line": "lab-station"})
                .raise_for_status()
                .json()["id"]
            )
            with desktop(profile) as call:
                assert call("state")["lab"]
                preview = record(call)
                first = preview["summary"]["intervals"][0]
                assert (
                    first["alpha"]["attempts"]
                    and first["beta"]["attempts"]
                    and first["tcp"]["attempts"]
                )
                assert first["health"] == ["up", "up"]
                assert not call("transfers")
                item = call(
                    "share",
                    preview=preview["preview"],
                    code=issue(http, case),
                    support=True,
                    training=False,
                )
                assert item["state"] == "linked"
                private(
                    snapshot, json.dumps({"case": case, "receipt": item["receipt"]["id"]}).encode()
                )
        saved = json.loads(secret(snapshot))
        path = "cases/" + saved["case"]
        reports = http.get(path).raise_for_status().json()["reports"]
        assert [r["id"] for r in reports] == [saved["receipt"]]
        with desktop(profile) as call:
            items = call("transfers")
            assert len(items) == 1 and items[0]["receipt"]["id"] == saved["receipt"]
            assert items[0]["attempts"] == 1 and not items[0]["training"]
            if restart:
                assert call("withdraw", id=items[0]["id"], erase=True)["state"] == "erased"
                assert not http.get(path).raise_for_status().json()["reports"]
        assert http.delete("sessions").status_code == 204
    return {
        "ready": True,
        "sites": 2,
        "quorum": True,
        "worker": True,
        "receipts": 1,
        "attempts": 1,
        "after_restart": restart,
        "erased": restart,
        "training": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--restart", action="store_true")
    args = parser.parse_args()
    print(json.dumps(check(args.root, args.restart), indent=2))
