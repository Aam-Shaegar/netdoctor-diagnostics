import json
import os
import selectors
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

from control.lab import stop
from tests.lab import ORIGIN, check


def run() -> None:
    env = {
        **os.environ,
        "ND_ENV": "production",
        "PGHOST": "unused.invalid",
        "ND_PARTNERS_FILE": "unused",
        "ND_DATABASE_URL": "unused",
    }
    args = [sys.executable, "-u", "-m", "deploy.lab", *sys.argv[1:]]
    child = subprocess.Popen(args, stdout=subprocess.PIPE, env=env, start_new_session=True)
    assert child.stdout
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ)
            assert selector.select(35), "Нет сообщения о старте"
            first = child.stdout.readline().decode()
            assert first.startswith("Готов временный стенд")
            for _ in range(3):
                child.stdout.readline()
            staff = Path(child.stdout.readline().decode().strip())
        assert staff.parent.parent.name.startswith("nd-lab-")
        assert staff.stat().st_mode & 0o077 == 0
        assert set(json.loads(staff.read_bytes())) == {"agent", "admin", "engineer", "supervisor"}
        with httpx.Client(timeout=4, trust_env=False) as http:
            info = http.get(ORIGIN + "/install/info.json").raise_for_status().json()
            assert info["point"] == "http://127.0.0.1:8711"
            assert bool(info["artifacts"]) == ("--catalog" in sys.argv)
            response = http.head(info["point"] + "/v1/ping", headers={"Origin": ORIGIN})
            assert response.headers["access-control-allow-origin"] == ORIGIN
            assert not http.head(
                info["point"] + "/v1/ping", headers={"Origin": "https://example.invalid"}
            ).headers.get("access-control-allow-origin")
        print(json.dumps(check(staff.parent.parent, False)))
        print(json.dumps(check(staff.parent.parent, True)))
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=30)
            except subprocess.TimeoutExpired:
                stop(child)
    assert child.returncode == 0
    assert not staff.parent.parent.exists()
    for port in (8710, 8711, 8712):
        with socket.socket() as test:
            test.settimeout(1)
            assert test.connect_ex(("127.0.0.1", port))
    start = time.monotonic()
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        from control.loopback import start as listen

        try:
            other = listen("cabinet", occupied.getsockname()[1], {})
        except OSError:
            pass
        else:
            stop(other)
            raise AssertionError("Порт не должен быть разделён")
    assert time.monotonic() - start < 2
    print(
        json.dumps(
            {"cleanup": True, "occupied_port": "rejected", "artifacts": len(info["artifacts"])}
        )
    )


if __name__ == "__main__":
    run()
