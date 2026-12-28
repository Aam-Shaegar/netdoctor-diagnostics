import argparse
import hashlib
import json
import os
import platform
import selectors
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path

import httpx

from control.lab import points, publish

UPSTREAM = (18711, 18712)


class Progress:
    def __init__(self) -> None:
        self.successes = 0
        self.pending = b""
        self.first: float | None = None

    def accept(self, block: bytes) -> None:
        self.pending += block
        while b"\r\n\r\n" in self.pending:
            header, self.pending = self.pending.split(b"\r\n\r\n", 1)
            if header.startswith(b"HTTP/1.1 204 "):
                self.successes += 1
                if self.first is None:
                    self.first = time.monotonic()
        if len(self.pending) > 8192:
            raise RuntimeError("Некорректный ответ контрольного стенда")


class Counter(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, port: int, target: int) -> None:
        self.target = target
        self.total = 0
        self.handshakes = 0
        self.connections = 0
        self.first: float | None = None
        self.successes = 0
        self.lock = threading.Lock()
        super().__init__(("127.0.0.1", port), Pipe)


class Pipe(socketserver.BaseRequestHandler):
    server: Counter

    def handle(self) -> None:
        with self.server.lock:
            self.server.connections += 1
        progress = Progress()
        sent = False
        with (
            socket.create_connection(("127.0.0.1", self.server.target), 2) as node,
            selectors.DefaultSelector() as streams,
        ):
            streams.register(self.request, selectors.EVENT_READ, node)
            streams.register(node, selectors.EVENT_READ, self.request)
            while ready := streams.select(12):
                for key, _ in ready:
                    if not isinstance(key.fileobj, socket.socket):
                        raise TypeError("Ожидался сокет стенда")
                    block = key.fileobj.recv(65536)
                    if not block:
                        if not sent and key.fileobj is self.request:
                            with self.server.lock:
                                self.server.handshakes += 1
                        return
                    if key.fileobj is self.request:
                        sent = True
                    key.data.sendall(block)
                    with self.server.lock:
                        if key.fileobj is node:
                            previous = progress.successes
                            progress.accept(block)
                            self.server.successes += progress.successes - previous
                            if self.server.first is None:
                                self.server.first = progress.first
                        self.server.total += len(block)


def cpu_time(child: subprocess.Popen[bytes]) -> float:
    if sys.platform != "win32":
        import resource

        used = resource.getrusage(resource.RUSAGE_CHILDREN)
        return used.ru_stime + used.ru_utime
    import ctypes

    times = [ctypes.c_ulonglong() for _ in range(4)]
    if not ctypes.windll.kernel32.GetProcessTimes(
        ctypes.c_void_p(int(child._handle)), *(ctypes.byref(t) for t in times)
    ):
        raise ctypes.WinError()
    return (times[2].value + times[3].value) / 10_000_000


def measure(
    binary: Path,
    seconds: int,
    ports: tuple[int, int],
    nodes: tuple[int, int] = UPSTREAM,
    *,
    webview: bool = False,
) -> dict[str, object]:
    if not 30 <= seconds <= 86400:
        raise ValueError("Длительность должна составлять от 30 до 86400 секунд")
    if len(set(ports + nodes)) != 4 or any(not 1024 <= p <= 65535 for p in ports + nodes):
        raise ValueError("Для стенда нужны четыре разных пользовательских порта")
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    targets = tuple(f"http://127.0.0.1:{port}" for port in nodes)
    with (
        points(nodes) as (_, keys),
        httpx.Client(timeout=2, trust_env=False) as http,
        tempfile.TemporaryDirectory() as directory,
        ExitStack() as stack,
    ):
        publish(http, keys, (targets[0], targets[1]))
        counters = []
        for port, upstream in zip(ports, nodes, strict=True):
            counter = stack.enter_context(Counter(port, upstream))
            threading.Thread(target=counter.serve_forever, daemon=True).start()
            stack.callback(counter.shutdown)
            counters.append(counter)
        start = time.monotonic()
        command = [str(binary), "background-measured" if webview else "background", str(seconds)]
        group = None
        details = {}
        with subprocess.Popen(
            command,
            env={**os.environ, "ND_LOCAL_DIR": directory},
            stdout=subprocess.PIPE,
            stdin=subprocess.PIPE if webview else subprocess.DEVNULL,
        ) as child:
            before = 0.0 if sys.platform == "win32" else cpu_time(child)
            try:
                if webview and sys.platform == "win32":
                    from tests.windows_job import Job

                    group = Job(child)
                    stack.callback(group.close)
                if webview:
                    if child.stdin is None:
                        raise RuntimeError("Невозможно разрешить запуск стенда")
                    child.stdin.write(b"\x01")
                    child.stdin.flush()
                while True:
                    try:
                        data, _ = child.communicate(timeout=15)
                        break
                    except subprocess.TimeoutExpired:
                        if time.monotonic() - start > seconds + 60:
                            raise TimeoutError("Клиент не завершил фоновый сеанс") from None
                        publish(http, keys, (targets[0], targets[1]))
                if child.returncode:
                    raise RuntimeError("Ошибка фонового клиента")
                cpu = cpu_time(child) - before
            finally:
                if child.poll() is None:
                    child.terminate()
            elapsed = time.monotonic() - start
        scope = "process" if sys.platform == "win32" else "waited_children"
        if group is not None:
            measured, count, active = group.finish()
            if measured < 0 or count < 1:
                raise RuntimeError("Не получены данные о группе процессов")
            scope = "windows_job"
            details = {
                "main_cpu_seconds": round(cpu, 4),
                "job_total_processes": count,
                "job_active_after_exit": active,
            }
            cpu = max(cpu, measured)
        observed = json.loads(data)
        if webview and observed.get("runtime") != "tauri-webview":
            raise RuntimeError("Неподходящий процесс интерфейса")
        intervals = observed["intervals"]
        if not intervals or elapsed < seconds or any(row["load_bytes"] for row in intervals):
            raise RuntimeError("Наблюдение не выдержало длительность или запустило лишнюю нагрузку")
        totals = [counter.successes for counter in counters]
        retained = [
            sum(row[key]["attempts"] - row[key]["missed"] for row in intervals)
            for key in ("alpha", "beta")
        ]
        handshakes = [counter.handshakes for counter in counters]
        if min(*totals, handshakes[0]) < seconds // 30 * 0.95:
            raise RuntimeError("Контрольные точки были недоступны или процесс приостановлен")
        return {
            "runtime": observed.get("runtime", "rust-cli"),
            "rules": observed.get("rules"),
            "os_release": platform.release(),
            "platform": platform.system(),
            "arch": platform.machine(),
            "binary_sha256": digest,
            "wall_seconds": round(elapsed, 3),
            "cpu_seconds": round(cpu, 4),
            "cpu_scope": scope,
            "render_suspends": observed.get("render_suspends"),
            "render_restores": observed.get("render_restores"),
            **details,
            "cpu_percent_of_one_core": round(100 * cpu / elapsed, 5),
            "http_bytes_both_directions": sum(c.total for c in counters),
            "tcp_connections_total": [c.connections for c in counters],
            "includes_transport_headers": False,
            "loopback": True,
            "first_response_seconds": round(min(c.first for c in counters if c.first) - start, 3),
            "successful_http_responses": totals,
            "tcp_connections_without_payload": handshakes,
            "retained_in_ring": retained,
            "meets_local_budgets": (
                100 * cpu / elapsed <= 1.0
                and sum(c.total for c in counters) <= 5_000_000 * seconds / 3600
            )
            if seconds >= 3600
            else None,
            "duration_target": seconds,
            "intervals": len(intervals),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=3600, choices=range(30, 86401), metavar="N")
    parser.add_argument("--ports", type=int, nargs=2, default=(8711, 8712))
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--webview", action="store_true")
    parser.add_argument("--nodes", type=int, nargs=2, default=UPSTREAM)
    args = parser.parse_args()
    if args.webview and args.binary is None:
        parser.error("--webview требует --binary с путём к примеру webview")
    default = Path(os.environ.get("CARGO_TARGET_DIR", "target")) / "release/netdoctor"
    if sys.platform == "win32":
        default = default.with_suffix(".exe")
    print(
        json.dumps(
            measure(
                args.binary or default,
                args.seconds,
                tuple(args.ports),
                tuple(args.nodes),
                webview=args.webview,
            ),
            indent=2,
        )
    )
