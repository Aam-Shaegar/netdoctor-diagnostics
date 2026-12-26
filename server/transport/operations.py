from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import UUID4, Field, StrictBool, field_validator

from ..domain import Policy, Role, StaffChange
from ..schemas import Body, Minor
from ..service.operations import Operations
from . import Token

Node = Literal["alpha", "beta"]
Number = Annotated[int, Field(strict=True, ge=1, le=2_000_000_000)]
Client = Annotated[str, Field(pattern=r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")]


class Revision(Body):
    revision: Number
    nodes: list[Node] = Field(max_length=2)

    @field_validator("nodes")
    @classmethod
    def unique_nodes(cls, value: list[Node]) -> list[Node]:
        if len(set(value)) != len(value):
            raise ValueError("Повтор узла")
        return value


class PolicyRequest(Revision):
    grant_seconds: int = Field(strict=True, ge=30, le=600)
    report_days: int = Field(strict=True, ge=1, le=14)
    monthly_cap: int = Field(strict=True, ge=0, le=10_000_000)
    pilot: StrictBool
    setup_minor: Minor
    line_minor: Minor
    minute_minor: Minor
    visit_minor: Minor
    allowed_clients: list[Client] = Field(min_length=1, max_length=20)
    integration: StrictBool

    @field_validator("allowed_clients")
    @classmethod
    def versions(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("Повтор версии")
        return value


class Employee(Revision):
    role: Role
    enabled: StrictBool
    reassign_to: UUID4 | None = None


class Incident(Body):
    node: Node
    hour_utc: int = Field(strict=True, ge=0, le=1_139_568)


class Restore(Body):
    version: Number


def routes(service: Operations) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/settings")
    def settings(token: Token) -> dict[str, Any]:
        return service.settings(token)

    @router.put("/settings")
    def configure(value: PolicyRequest, token: Token) -> dict[str, int]:
        return service.configure(token, Policy(**value.model_dump()))

    @router.put("/staff/{user}")
    def employee(user: UUID, value: Employee, token: Token) -> dict[str, int]:
        return service.staff(token, user, StaffChange(**value.model_dump()))

    @router.get("/incidents")
    def network(token: Token) -> dict[str, Any]:
        return service.network(token)

    @router.post("/incidents", status_code=201)
    def register(value: Incident, token: Token) -> dict[str, Any]:
        return service.register(token, value.node, value.hour_utc)

    @router.post("/incidents/{incident}/restore")
    def restore(incident: UUID, value: Restore, token: Token) -> dict[str, Any]:
        return service.restore(token, incident, value.version)

    return router
