from collections.abc import Callable
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import UUID4

from ..domain import Case, Receipt, Rejected, Unsealed
from ..schemas import Credentials, Envelope, LinkRequest, NewCase
from ..service import Service
from .responses import CaseDetail, IssuedLink, SessionInfo


def bearer(
    authorization: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> str:
    if authorization is None or not 40 <= len(authorization.credentials) <= 80:
        raise Rejected(401, "session_required")
    return authorization.credentials


Token = Annotated[str, Depends(bearer)]
IdempotencyKey = Annotated[UUID4, Header(alias="Idempotency-Key")]


ClientVersion = Annotated[
    str, Header(alias="X-ND-Client", pattern=r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")
]


def routes(
    service: Service,
    fingerprint: Callable[[dict[str, Any]], bytes],
    bound: Callable[[], UUID | None],
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.post("/sessions", status_code=201, response_model=SessionInfo)
    def login(value: Credentials) -> dict[str, Any]:
        return service.login(value.organization, value.login, value.credential, value.otp)

    @router.delete("/sessions", status_code=204)
    def logout(token: Token) -> Response:
        service.logout(token)
        return Response(status_code=204)

    @router.post("/cases", status_code=201)
    def create_case(value: NewCase, token: Token) -> Case:
        return service.create_case(token, value.reference, value.line)

    @router.get("/cases")
    def cases(token: Token) -> list[Case]:
        return service.cases(token)

    @router.get("/cases/{case_id}", response_model=CaseDetail, response_model_exclude_unset=True)
    def detail(case_id: UUID, token: Token) -> dict[str, Any]:
        return service.detail(token, case_id)

    @router.post("/report-links", status_code=201, response_model=IssuedLink)
    def issue(value: LinkRequest, token: Token) -> dict[str, Any]:
        return service.issue(token, value.case_id, value.seconds)

    @router.delete("/report-links/{grant_id}", status_code=204)
    def cancel(grant_id: UUID, token: Token) -> Response:
        service.cancel(token, grant_id)
        return Response(status_code=204)

    def match_installation(installation: UUID4) -> None:
        if bound() != installation:
            raise Rejected(410, "site_changed")

    assigned = APIRouter(
        prefix="/companies/{installation}", dependencies=[Depends(match_installation)]
    )

    @router.post("/reports")
    def share(value: Envelope, key: IdempotencyKey, client: ClientVersion) -> Receipt:
        return accept(value, key, client, None)

    @assigned.post("/reports")
    def assigned_report(
        value: Envelope,
        key: IdempotencyKey,
        client: ClientVersion,
        days: Annotated[int, Header(alias="X-ND-Retention-Days", ge=1, le=14)],
    ) -> Receipt:
        return accept(value, key, client, days)

    def accept(value: Envelope, key: IdempotencyKey, client: str, days: int | None) -> Receipt:
        if value.key != key:
            raise Rejected(409, "idempotency_conflict")
        return service.share(
            Unsealed(
                value.key,
                fingerprint(
                    {
                        "client": client,
                        **(
                            {"retention": days, "installation": str(bound())}
                            if days is not None
                            else {}
                        ),
                        **value.model_dump(mode="json", by_alias=True, exclude_unset=True),
                    }
                ),
                value.code,
                value.permission.deadline(),
                value.permission.support,
                value.permission.training,
                value.summary.model_dump(mode="json", by_alias=True, exclude_unset=True),
                value.summary.session,
                value.revoke_key,
                client,
                days,
            )
        )

    receipts = APIRouter()

    @receipts.post("/reports/{receipt_id}/revoke", status_code=204)
    def revoke(receipt_id: UUID, token: Token) -> Response:
        service.revoke(receipt_id, token, erase=False)
        return Response(status_code=204)

    @receipts.delete("/reports/{receipt_id}", status_code=204)
    def erase(receipt_id: UUID, token: Token) -> Response:
        service.revoke(receipt_id, token, erase=True)
        return Response(status_code=204)

    @receipts.post("/report-operations/{operation}/receipt")
    def locate(operation: UUID4, token: Token) -> Receipt:
        return service.locate(operation, token)

    @receipts.delete("/report-operations/{operation}", status_code=204)
    def abort(operation: UUID4, token: Token) -> Response:
        service.abort(operation, token)
        return Response(status_code=204)

    router.include_router(receipts)
    assigned.include_router(receipts)
    router.include_router(assigned)
    return router
