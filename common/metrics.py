import os
import secrets
from collections.abc import Callable
from pathlib import Path
from time import perf_counter, process_time

from fastapi import FastAPI, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .files import secret

PATH = "/internal/metrics"


class Traffic:
    def __init__(self, app: ASGIApp, registry: CollectorRegistry):
        self.app = app
        self.totals = Counter(
            "netdoctor_http_requests",
            "Completed HTTP requests",
            ["family", "status"],
            registry=registry,
        )
        self.seconds = Histogram(
            "netdoctor_http_request_seconds",
            "Response latency in seconds",
            ["family"],
            registry=registry,
        )
        self.working = Gauge("netdoctor_http_active", "Active requests", registry=registry)
        Gauge(
            "netdoctor_process_cpu_seconds", "CPU time of this process", registry=registry
        ).set_function(process_time)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] == PATH:
            await self.app(scope, receive, send)
            return
        family = scope["path"].split("/", 2)[1]
        if family not in ("api", "v1", "health", "internal", "install", "portal"):
            family = "other"
        code = 500
        started = perf_counter()

        async def measured(message: Message) -> None:
            nonlocal code
            if message["type"] == "http.response.start":
                code = message["status"]
            await send(message)

        finished = False
        with self.working.track_inprogress():
            try:
                await self.app(scope, receive, measured)
                finished = True
            finally:
                self.seconds.labels(family).observe(perf_counter() - started)
                self.totals.labels(
                    family, str(code // 100) + "xx" if finished else "interrupted"
                ).inc()


def instrument(app: FastAPI, snapshot: Callable[[], dict[str, float]] | None = None) -> None:
    path = os.getenv("ND_METRICS_FILE")
    if not path:
        return
    key = secret(Path(path))
    if len(key) < 32 or not key.isascii() or any(b <= 32 or b >= 127 for b in key):
        raise ValueError("Нужен отдельный ключ мониторинга без пробелов")
    registry = CollectorRegistry()
    app.add_middleware(Traffic, registry=registry)
    gauges = (
        {
            name: Gauge("netdoctor_" + name, description, registry=registry)
            for name, description in (
                ("worker_last_success_seconds", "Last completed queue check in Unix time"),
                ("queue_pending", "Undelivered events"),
                ("queue_failed", "Events requiring intervention"),
                ("queue_oldest_seconds", "Age of the oldest queued event in seconds"),
            )
        }
        if snapshot
        else {}
    )

    @app.get(PATH, include_in_schema=False)
    def metrics(request: Request) -> Response:
        if not secrets.compare_digest(
            request.headers.get("authorization", "").encode(), b"Bearer " + key
        ):
            return Response(status_code=404)
        if snapshot:
            for name, value in snapshot().items():
                gauges[name].set(value)
        return Response(
            generate_latest(registry),
            headers={"Content-Type": CONTENT_TYPE_LATEST, "Cache-Control": "no-store"},
        )
