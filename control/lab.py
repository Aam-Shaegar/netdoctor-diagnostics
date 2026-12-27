import argparse
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx

from common.files import private

from .watch import poll

HOSTS = ("http://127.0.0.1:8711", "http://127.0.0.1:8712")


def stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


@contextmanager
def points(
    ports: tuple[int, int],
) -> Iterator[tuple[list[subprocess.Popen[bytes]], dict[str, str]]]:
    keys = {site: secrets.token_urlsafe(32) for site in ("east", "west")}
    processes: list[subprocess.Popen[bytes]] = []
    with tempfile.TemporaryDirectory() as root:
        path = Path(root) / "witness"
        private(path, json.dumps(keys).encode())
        try:
            for port in ports:
                args = [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "control.point:create_app",
                    "--factory",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--no-access-log",
                    "--log-level",
                    "warning",
                ]
                processes.append(
                    subprocess.Popen(args, env={**os.environ, "ND_WITNESS_FILE": str(path)})
                )
            with httpx.Client(timeout=1, trust_env=False) as http:
                for port in ports:
                    for _ in range(100):
                        if any(p.poll() is not None for p in processes):
                            raise RuntimeError("Узел не запущен. Проверьте порты")
                        try:
                            reply = http.head(f"http://127.0.0.1:{port}/v1/ping")
                            if reply.status_code == 204 and "X-ND-Until" in reply.headers:
                                break
                        except httpx.TransportError:
                            time.sleep(0.1)
                    else:
                        raise TimeoutError("Нет готовности узла")
            yield processes, keys
        finally:
            for process in processes:
                stop(process)


def publish(http: httpx.Client, keys: dict[str, str], targets: tuple[str, str]) -> None:
    for site, key in keys.items():
        if not poll(http, targets, site, key):
            raise RuntimeError("Сводка не доставлена")


def fault_test(http: httpx.Client, keys: dict[str, str], first: subprocess.Popen[bytes]) -> None:
    healthy = http.head(HOSTS[1] + "/v1/ping").headers
    if healthy["X-ND-Alpha"] != "up" or healthy["X-ND-Beta"] != "up":
        raise RuntimeError("Не подтверждена исходная доступность")
    stop(first)
    time.sleep(1.1)
    publish(http, keys, HOSTS)
    executable = (
        Path(os.environ.get("CARGO_TARGET_DIR", "target"))
        / os.getenv("ND_PROFILE", "debug")
        / "netdoctor"
    )
    if sys.platform == "win32":
        executable = executable.with_suffix(".exe")
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.check_output(
            [executable, "check", "10"], env={**os.environ, "ND_LOCAL_DIR": tmp}, timeout=30
        )
    summary = json.loads(result)
    span = summary["intervals"][0]
    if (
        summary["first"]["evidence"] != "instrument_down"
        or summary["first"]["cause"] is not None
        or span["health"] != ["down", "up"]
        or not span["beta"]["attempts"]
        or span["beta"]["missed"]
    ):
        raise RuntimeError("Ошибка изоляции недоступной точки")
    print("ND-03", span["health"], span["beta"]["attempts"], summary["first"]["evidence"])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fault-test", action="store_true")
    args = parser.parse_args()
    with (
        points((8711, 8712)) as (processes, keys),
        httpx.Client(timeout=2, trust_env=False) as http,
    ):
        publish(http, keys, HOSTS)
        if args.fault_test:
            fault_test(http, keys, processes[0])
            return
        print("Две локальные точки готовы. Остановка Ctrl+C", flush=True)
        while True:
            time.sleep(15)
            publish(http, keys, HOSTS)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Контрольные точки остановлены")
