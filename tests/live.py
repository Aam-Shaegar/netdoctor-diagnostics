import json
import os
import socket
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import uvicorn
from starlette.responses import Response

from server.app import create
from server.database import Database
from server.partner import PartnerHTTP
from server.service.dispatch import Dispatcher
from tests.api_helpers import Harness, isolated, restricted
from tests.partner_fixture import Receiver


@contextmanager
def serve(application, port):
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        server = uvicorn.Server(
            uvicorn.Config(application, access_log=False, log_level="critical", proxy_headers=False)
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            if not server.started:
                raise RuntimeError("Тестовый сервер не запустился")
            yield listener.getsockname()[1]
        finally:
            server.should_exit = True
            thread.join(10)
            assert not thread.is_alive()


def binary(name="netdoctor"):
    root = Path(os.environ.get("CARGO_TARGET_DIR", "target"))
    folder = os.getenv("ND_PROFILE", "debug")
    return root / folder / (name + ".exe" if os.name == "nt" else name)


@contextmanager
def desktop(directory):
    proc = subprocess.Popen(
        [binary(), "stdio"],
        env={**os.environ, "ND_LOCAL_DIR": str(directory)},
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )

    def call(op, **fields):
        proc.stdin.write(json.dumps({"op": op, **fields}) + "\n")
        proc.stdin.flush()
        result = json.loads(proc.stdout.readline())
        if "error" in result:
            raise RuntimeError(result["error"])
        return result["value"]

    try:
        yield call
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)
        proc.stdout.close()
        assert proc.returncode == 0


def record(call):
    call(
        "begin",
        settings={
            "symptom": "disconnect",
            "background": False,
            "duration_secs": 180,
            "budget_kb": 5000,
            "gateway": False,
            "radio": False,
        },
    )
    call("mark")
    done = call("stop")
    preview = call("preview", id=done["last"])
    assert "samples" not in str(preview["summary"])
    return preview


def issue(http, case):
    grant = http.post("report-links", json={"case_id": case}).raise_for_status().json()
    return grant["code"]


def run(api, work, config):
    app = create(restricted(api.dsn), api.key, partners=config)
    lost = []

    @app.middleware("http")
    async def lose_first_answer(request, call_next):
        result = await call_next(request)
        if request.url.path == "/api/v1/reports" and not lost and result.status_code == 200:
            lost.append(True)
            return Response(status_code=503)
        return result

    with (
        serve(app, 8710),
        httpx.Client(base_url="http://127.0.0.1:8710/api/v1/", trust_env=False) as http,
    ):
        login = http.post("sessions", json=api.credentials()).raise_for_status().json()
        http.headers["Authorization"] = "Bearer " + login["token"]
        case = (
            http.post("integration/import", json={"reference": "test-first"})
            .raise_for_status()
            .json()["id"]
        )
        with desktop(work / "home") as call:
            p = record(call)
            assert not call("transfers")
            q = call(
                "share", preview=p["preview"], code=issue(http, case), support=True, training=False
            )
            assert lost and q["state"] == "queued", q["state"]
            detail = http.get("cases/" + case).raise_for_status().json()
            assert len(detail["reports"]) == 1
            report = detail["reports"][0]
            assert report["summary"] == p["summary"]
        time.sleep(5.1)
        with desktop(work / "home") as call:
            item = call("transfers")[0]
            assert item["state"] == "linked" and item["attempts"] == 2
            assert item["receipt"]["id"] == report["id"]
            assert api.query("SELECT count(*) FROM report_bodies WHERE training") == [(0,)]
            assert api.query("SELECT count(*) FROM receipts") == [(1,)]
            assert api.query("SELECT count(*) FROM active_lines") == [(1,)]
            assert not api.query("SELECT id FROM label_evidence")
            assert call("withdraw", id=item["id"], erase=False)["state"] == "revoked"
            assert not http.get("cases/" + case).json()["reports"]
            assert call("withdraw", id=item["id"], erase=True)["state"] == "erased"
            assert not api.query("SELECT receipt_id FROM report_bodies")
        print(
            "HTTP ND-08 OK · 2 попытки, одна квитанция, допусков к обучению 0, отзыв, удаление",
            flush=True,
        )
        subprocess.run(
            ["node", "tests/desktop.mjs"],
            check=True,
            env={**os.environ, "ND_TEST_LINK": issue(http, case)},
        )
        assert api.query("SELECT count(*) FROM receipts") == [(2,)]
        assert api.query("SELECT count(*) FROM active_lines") == [(1,)]
        assert api.query("SELECT count(*) FROM service_events") == [(2,)]
        assert not api.query("SELECT receipt_id FROM report_bodies")


def main():
    with (
        tempfile.TemporaryDirectory() as folder,
        isolated(os.environ["ND_TEST_DATABASE_URL"]) as dsn,
    ):
        work = Path(folder)
        api = Harness(dsn, work)
        target = Receiver(work)
        with serve(target.app, 0) as port:
            config = target.configure(dsn, port)
            run(api, work, config)
            db = Database(restricted(dsn, "nd_delivery"))
            db.start()
            try:
                worker = Dispatcher(db, PartnerHTTP.load(config))
                for _ in range(3):
                    assert worker.step("north") == "delivered"
                assert worker.step("north") == "idle"
                assert [row["kind"] for row in target.events()] == ["created", "linked", "linked"]
                print(
                    "Тестовая система заявок получила 3 события по двум устройствам и одной линии"
                )
            finally:
                db.close()


if __name__ == "__main__":
    main()
