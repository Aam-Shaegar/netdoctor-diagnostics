from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter

from ..domain import Outcome
from ..schemas import OutcomeRequest
from ..service.accounting import AccountingService
from . import Token
from .responses import MonthlyReport, OutcomeResult, Quality


def routes(service: AccountingService) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.post("/cases/{case_id}/outcomes", status_code=201, response_model=OutcomeResult)
    def outcomes(case_id: UUID, value: OutcomeRequest, token: Token) -> dict[str, Any]:
        return service.outcome(token, case_id, Outcome(**value.model_dump()))

    @router.get("/quality", response_model=Quality)
    def quality(period: date, token: Token) -> dict[str, Any]:
        return Quality.model_validate(service.quality(token, period), extra="ignore").model_dump()

    @router.get("/quality/monthly", response_model=MonthlyReport)
    def monthly(period: date, token: Token) -> dict[str, Any]:
        return service.quality(token, period)

    return router
