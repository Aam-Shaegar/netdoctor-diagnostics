from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import Field, StrictBool, field_validator

from ..domain import Role
from ..schemas import Body, Name
from ..service.team import Team
from . import Token
from .operations import Node, Number
from .responses import RevisionResult, SessionInfo

AccessKey = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{43}$")]


class InvitationRequest(Body):
    login: Name
    role: Role
    nodes: list[Node] = Field(max_length=2)

    @field_validator("nodes")
    @classmethod
    def unique(cls, value: list[Node]) -> list[Node]:
        if len(set(value)) != len(value):
            raise ValueError("Повтор узла")
        return value


class InvitationInfo(InvitationRequest):
    id: UUID
    expires: datetime


class InvitationCreated(InvitationInfo):
    code: AccessKey


class PendingInvitation(InvitationInfo):
    claimed: bool


class AccessPolicy(Body):
    revision: Number
    require_otp: StrictBool


class TeamInfo(Body):
    policy: AccessPolicy
    invitations: list[PendingInvitation]


class EnrollmentRequest(Body):
    organization: Name
    code: AccessKey


class Enrollment(Body):
    organization: Name
    login: Name
    role: Role
    credential: AccessKey
    factor: str = Field(pattern=r"^[A-Z2-7]{32}$")
    expires: datetime


class Confirmation(Body):
    otp: str = Field(pattern=r"^[0-9]{6}$")


class Activation(Confirmation):
    organization: Name
    credential: AccessKey


class Confirmed(Body):
    stepped_until: datetime


def routes(service: Team) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/team", response_model=TeamInfo)
    def team(token: Token) -> dict[str, Any]:
        return service.read(token)

    @router.put("/team", response_model=RevisionResult)
    def policy(value: AccessPolicy, token: Token) -> dict[str, int]:
        return service.policy(token, value.revision, value.require_otp)

    @router.post("/invitations", status_code=201, response_model=InvitationCreated)
    def issue_invitation(value: InvitationRequest, token: Token) -> dict[str, Any]:
        return service.invite(token, value.login, value.role, list(value.nodes))

    @router.delete("/invitations/{invite}", status_code=204)
    def withdraw(invite: UUID, token: Token) -> Response:
        service.withdraw(token, invite)
        return Response(status_code=204)

    @router.post("/enrollments/begin", response_model=Enrollment)
    def enroll(value: EnrollmentRequest) -> dict[str, Any]:
        return service.enroll(value.organization, value.code)

    @router.post("/enrollments/activate", status_code=201, response_model=SessionInfo)
    def activate(value: Activation) -> dict[str, Any]:
        return service.activate(value.organization, value.credential, value.otp)

    @router.post("/sessions/confirm", response_model=Confirmed)
    def confirm(value: Confirmation, token: Token) -> dict[str, datetime]:
        return service.confirm(token, value.otp)

    return router
