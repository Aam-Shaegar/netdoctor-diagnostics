import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg
import psycopg_pool
from cryptography.fernet import InvalidToken
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import RequestResponseEndpoint

from common.environment import enforce_https, managed
from common.files import secret
from common.metrics import instrument
from common.publication import Publication
from common.site import Site

from .adapters import Vault, fingerprint
from .database import Database, configured_dsn
from .domain import Rejected
from .partner import PartnerHTTP
from .service import Service, utc
from .service.accounting import AccountingService
from .service.company import Company
from .service.dispatch import Integration
from .service.operations import Operations
from .service.team import Team
from .transport import routes
from .transport.accounting import routes as accounting_routes
from .transport.company import routes as company_routes
from .transport.dispatch import routes as dispatch_routes
from .transport.install import origin
from .transport.install import routes as install_routes
from .transport.operations import routes as operations_routes
from .transport.responses import Problem
from .transport.team import routes as team_routes

MAX_BYTES = 131_072
DEPENDENCY_ERRORS = (
    psycopg.Error,
    psycopg_pool.PoolTimeout,
    psycopg_pool.TooManyRequests,
    InvalidToken,
)


def error(code: str, status: int) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status, headers={"Cache-Control": "no-store"})


def create(
    dsn: str,
    key: bytes,
    now: Callable[[], datetime] = utc,
    partners: Path | None = None,
    publication: Publication | None = None,
    web_point: str | None = None,
    site: Site | None = None,
    require_binding: bool = False,
) -> FastAPI:
    point = origin(web_point or (site.alpha if site else None))
    if site and point != site.alpha:
        raise ValueError("Точка страницы установки не совпадает с профилем сайта")
    vault = Vault(key)
    slug = site.organization if site else None
    environment = os.getenv("ND_ENV", "development")
    database = Database(
        dsn,
        organization=slug,
        proof=lambda org: vault.binding(environment, org, slug or ""),
        require_binding=require_binding,
    )
    service = Service(database, vault, now)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            await run_in_threadpool(database.start)
            yield
        finally:
            await run_in_threadpool(database.close)

    app = FastAPI(
        title="NetDoctor",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
        responses={422: {"model": Problem}, 500: {"model": Problem}, 503: {"model": Problem}},
    )

    @app.exception_handler(Rejected)
    async def rejected(_: Request, exc: Rejected) -> Response:
        return error(exc.code, exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError) -> Response:
        return error("invalid_input", 422)

    @app.exception_handler(ResponseValidationError)
    async def invalid_output(_: Request, exc: ResponseValidationError) -> Response:
        return error("invalid_output", 500)

    @app.middleware("http")
    async def protect(request: Request, call_next: RequestResponseEndpoint) -> Response:
        try:
            if request.url.path.startswith("/api/") or request.url.path == "/install/company.json":
                length = request.headers.get("content-length", "0")
                if (
                    not length.isascii()
                    or not length.isdigit()
                    or len(length) > 8
                    or int(length) > MAX_BYTES
                ):
                    return error("request_too_large", 413)
                if request.headers.get("transfer-encoding"):
                    return error("length_required", 411)
                if request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
                    return error("origin_denied", 403)
                if (
                    int(length) > 0
                    and request.headers.get("content-type", "").split(";")[0] != "application/json"
                ):
                    return error("json_required", 415)
                address = request.client.host if request.client else "local"
                limit = (
                    30
                    if (
                        request.url.path.endswith("/reports")
                        or request.url.path
                        in {
                            "/api/v1/sessions",
                            "/api/v1/enrollments/begin",
                            "/api/v1/enrollments/activate",
                        }
                    )
                    else 300
                )
                await run_in_threadpool(service.limit, f"request/{limit}", address, limit)
            result = await call_next(request)
        except Rejected as exc:
            return error(exc.code, exc.status)
        except DEPENDENCY_ERRORS:
            return error("dependency_unavailable", 503)
        result.headers["Cache-Control"] = "no-store"
        result.headers["Referrer-Policy"] = "no-referrer"
        result.headers["X-Content-Type-Options"] = "nosniff"
        result.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; object-src 'none'"
        )
        if request.url.path.startswith("/install/") and point:
            result.headers["Content-Security-Policy"] += f"; connect-src 'self' {point}"
        if request.url.path.startswith("/portal/") and site:
            result.headers["Content-Security-Policy"] += (
                f"; connect-src 'self' {site.alpha} {site.beta}"
            )
        return result

    @app.get("/health/live")
    def live() -> dict[str, bool]:
        return {"live": True}

    @app.get("/health/ready")
    def ready() -> dict[str, Any]:
        if not database.ready():
            raise Rejected(503, "database_not_ready")
        return {"ready": True, "schema": "diagnose.v1"}

    app.include_router(routes(service, fingerprint, lambda: database.bound))
    app.include_router(team_routes(Team(service)))
    app.include_router(accounting_routes(AccountingService(service)))
    partner = PartnerHTTP.load(partners)
    app.include_router(dispatch_routes(Integration(service, partner)))
    app.include_router(operations_routes(Operations(service, partner)))
    root = Path(__file__).resolve().parents[1] / "dist"
    app.include_router(install_routes(publication, point))
    app.include_router(company_routes(Company(service, site)))
    studio = root / "studio" / "NetDoctor.html"
    if studio.is_file():

        @app.get("/portal/NetDoctor.html", include_in_schema=False)
        def download_studio() -> FileResponse:
            return FileResponse(studio, filename=studio.name, media_type="application/octet-stream")

    pilot = root / "pilot" / "NetDoctor.html"
    if pilot.is_file():

        @app.get("/portal/Pilot.html", include_in_schema=False)
        def download_pilot() -> FileResponse:
            return FileResponse(pilot, filename="Pilot.html", media_type="application/octet-stream")

    for page in ("portal", "install"):
        if (root / page).is_dir():
            app.mount("/" + page, StaticFiles(directory=root / page, html=True), name=page)
    instrument(app, database.delivery_health)
    return app


def factory() -> FastAPI:
    binding = os.environ.get("ND_REQUIRE_BINDING", "0")
    if binding not in {"0", "1"}:
        raise ValueError("Неизвестный режим привязки установки")
    site_file = os.environ.get("ND_SITE_FILE")
    site = Site.load(Path(site_file)) if site_file else None
    if local_site := os.getenv("ND_LAB_SITE"):
        if site or managed():
            raise ValueError("Нельзя смешивать стенд с отдельной установкой")
        site = Site.model_validate_json(local_site)
        if not site.local or site.organization != "lab":
            raise ValueError("Для временного стенда разрешены только локальные адреса")
    if managed():
        enforce_https(site.alpha if site else os.environ.get("ND_WEB_POINT", ""))
        if os.getenv("ND_ALLOW_TEST_DOWNLOADS") == "1":
            raise ValueError("Стенд и рабочая среда не раздают тестовые сборки")
    file = os.environ.get("ND_PARTNERS_FILE")
    root = os.environ.get("ND_PUBLICATION_DIR")
    catalog = (
        Publication.open(
            Path(root),
            os.environ["ND_PUBLICATION_KEY"],
            allow_test=os.getenv("ND_ALLOW_TEST_DOWNLOADS") == "1",
        )
        if root
        else None
    )
    return create(
        configured_dsn(),
        secret(Path(os.environ["ND_VAULT_FILE"])),
        partners=Path(file) if file else None,
        publication=catalog,
        web_point=os.environ.get("ND_WEB_POINT"),
        site=site,
        require_binding=binding == "1",
    )
