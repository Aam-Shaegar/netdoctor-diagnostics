import json
import os
import secrets
import time
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

from common.environment import enforce_https, managed
from common.files import secret
from common.metrics import instrument

from .status import Status, Vote


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    site: str = Field(pattern=r"^[a-z0-9_-]{1,32}$")
    at: int = Field(ge=0)
    alpha: bool
    beta: bool


def create_app() -> FastAPI:
    credentials: dict[str, str] = {}
    if source := os.environ.get("ND_WITNESS_FILE"):
        credentials = json.loads(secret(Path(source)))
        if len(set(credentials.values())) != len(credentials) or any(
            len(key) < 32 for key in credentials.values()
        ):
            raise ValueError("Для каждой площадки нужен отдельный ключ")
    if managed() and len(credentials) < 2:
        raise ValueError("Для подтверждения нужно не менее двух наблюдателей")
    status = Status()
    app = FastAPI(title="NetDoctor Control", version="1.0", docs_url=None, redoc_url=None)
    if origin := os.environ.get("ND_INSTALL_ORIGIN"):
        enforce_https(origin)
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[origin],
            allow_methods=["HEAD"],
            expose_headers=["X-ND-Alpha", "X-ND-Beta", "X-ND-Until"],
        )
    lock = Lock()
    loads: list[tuple[float, int]] = []
    data = bytes(262_144)
    part = data[:32_768]

    @app.head("/v1/ping", status_code=204)
    def ping() -> Response:
        return Response(status_code=204, headers=status.snapshot(int(time.time())))

    def transfer(content: bytes) -> Response:
        with lock:
            now = time.monotonic()
            loads[:] = [(at, size) for at, size in loads if at + 60 > now]
            if sum(size for _, size in loads) + len(content) > 60 * len(data):
                raise HTTPException(429, headers={"Retry-After": "60"})
            loads.append((now, len(content)))
        return Response(
            content,
            media_type="application/octet-stream",
            headers={"Cache-Control": "no-store, no-transform"},
        )

    @app.get("/v1/load")
    def load() -> Response:
        return transfer(data)

    @app.get("/v1/load/part")
    def load_part() -> Response:
        return transfer(part)

    @app.post("/internal/v1/witness", status_code=204)
    def witness(event: Update, authorization: str = Header(default="")) -> Response:
        expected = credentials.get(event.site)
        if expected is None or not secrets.compare_digest(
            authorization.encode(), f"Bearer {expected}".encode()
        ):
            raise HTTPException(403)
        if not status.submit(event.site, Vote(event.at, event.alpha, event.beta), int(time.time())):
            raise HTTPException(409)
        return Response(status_code=204)

    instrument(app)
    return app
