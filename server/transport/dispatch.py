from typing import Any
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import Field

from ..domain import Case
from ..schemas import Body
from ..service.dispatch import Integration
from . import Token
from .responses import DeliveryStatus


class ImportRequest(Body):
    reference: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,60}$")


def routes(service: Integration) -> APIRouter:
    router = APIRouter(prefix="/api/v1/integration")

    @router.post("/import", status_code=201)
    def import_case(value: ImportRequest, token: Token) -> Case:
        return service.import_case(token, value.reference)

    @router.get("", response_model=DeliveryStatus)
    def status(token: Token) -> dict[str, Any]:
        return service.status(token)

    @router.post("/{event}/retry", status_code=204)
    def retry(event: UUID, token: Token) -> Response:
        service.retry(token, event)
        return Response(status_code=204)

    return router
