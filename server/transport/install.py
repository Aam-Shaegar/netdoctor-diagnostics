import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response

from common.publication import Artifact, Publication

from ..domain import Rejected

LOCAL = {"127.0.0.1", "localhost", "::1"}


def origin(value: str | None) -> str | None:
    if not value:
        return None
    if not re.fullmatch(r"https?://[a-zA-Z0-9.-]+(:[1-9][0-9]{0,4})?", value):
        raise ValueError("Для контрольной точки нужен origin без пути и параметров")
    parts = urlsplit(value)
    if (
        not parts.hostname
        or parts.port == 0
        or (parts.scheme != "https" and parts.hostname not in LOCAL)
    ):
        raise ValueError("Вне стенда нужна точка HTTPS")
    return value


@dataclass(frozen=True)
class InstallInfo:
    point: str | None
    version: str | None
    channel: str | None
    publisher: str | None
    fingerprint: str | None
    artifacts: tuple[Artifact, ...]


def local_host(request: Request) -> bool:
    return bool(
        request.url.hostname in LOCAL
        and not any(
            header in request.headers for header in ("x-forwarded-for", "forwarded", "x-real-ip")
        )
    )


def local(request: Request) -> bool:
    return bool(request.client and request.client.host in LOCAL and local_host(request))


def routes(publication: Publication | None, point: str | None) -> APIRouter:
    router = APIRouter()

    def visible(request: Request) -> Publication | None:
        if publication is not None and publication.channel == "test" and not local(request):
            return None
        return publication

    @router.get("/install/info.json")
    def info(request: Request) -> InstallInfo:
        catalog = visible(request)
        test_point = point and urlsplit(point).hostname in LOCAL
        address = point if not test_point or local_host(request) else None
        if catalog is None:
            return InstallInfo(address, None, None, None, None, ())
        return InstallInfo(
            address,
            catalog.version,
            catalog.channel,
            catalog.publisher,
            catalog.fingerprint,
            catalog.artifacts,
        )

    @router.get(
        "/downloads/{file}",
        response_class=Response,
        responses={
            200: {
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                }
            }
        },
    )
    def download(request: Request, file: str) -> Response:
        catalog = visible(request)
        if not catalog or file not in catalog.contents:
            raise Rejected(404, "artifact_unavailable")
        return Response(
            catalog.contents[file],
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="{file}"',
                "Cross-Origin-Resource-Policy": "same-origin",
            },
        )

    return router
