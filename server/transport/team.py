from datetime import datetime
from typing import Annotated, Any, Literal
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


PageToken = Annotated[str, Field(min_length=80, max_length=1024, pattern=r"^[a-zA-Z0-9_-]+={0,2}$")]
EventGroup = Literal["sessions", "people", "settings", "operation"]


class ActivityFilter(Body):
    interval: Literal["day", "week", "month"] = "week"
    category: EventGroup | Literal["all"] = "all"
    login: Name | None = None
    cursor: PageToken | None = None


class ActiveAccount(Body):
    id: UUID
    login: Name
    role: Role
    total: int = Field(ge=1)
    others: int = Field(ge=0)
    latest: datetime


class AccountEvent(Body):
    at: datetime
    author: Name | None
    subject: Name | None
    kind: str = Field(pattern=r"^[a-z_]+\.[a-z_]+$")
    category: EventGroup


class AccountActivity(Body):
    since: datetime
    events: list[AccountEvent] = Field(max_length=25)
    next: PageToken | None
    accounts: list[ActiveAccount] = Field(max_length=100)
    truncated: bool


class Disconnected(Body):
    revoked: int = Field(ge=0)


def routes(service: Team) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.post("/team/activity", response_model=AccountActivity)
    def activity(value: ActivityFilter, token: Token) -> dict[str, Any]:
        return service.activity(token, value.interval, value.category, value.login, value.cursor)

    @router.delete("/team/{user}/sessions", response_model=Disconnected)
    def disconnect(user: UUID, token: Token) -> dict[str, int]:
        return service.disconnect(token, user)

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
