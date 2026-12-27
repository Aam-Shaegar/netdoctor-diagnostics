from datetime import date, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import Field, StrictBool, model_validator

from ..domain import Outcome
from ..schemas import Body, OutcomeRequest
from ..service.accounting import AccountingService
from . import Token
from .responses import MonthlyReport, OutcomeResult, Quality


class Unit(Body):
    code: str = Field(pattern=r"^[A-Z]{3}$")
    digits: int = Field(strict=True, ge=0, le=4)


class StoredUnit(Unit):
    registered_at: datetime


class UnitInfo(Body):
    unit: StoredUnit | None


class UnitChoice(Unit):
    revision: int = Field(strict=True, ge=1, le=2_000_000_000)
    minor_per_unit: int = Field(strict=True, ge=1, le=10000)
    all_periods: StrictBool

    @model_validator(mode="after")
    def confirm(self) -> "UnitChoice":
        if not self.all_periods or 10**self.digits != self.minor_per_unit:
            raise ValueError("Подтвердите единицы расчёта для всех периодов")
        return self


def routes(service: AccountingService) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/accounting/unit", response_model=UnitInfo)
    def unit(token: Token) -> dict[str, Any]:
        return service.unit(token)

    @router.put("/accounting/unit", response_model=UnitInfo)
    def choose_unit(token: Token, value: UnitChoice) -> dict[str, Any]:
        return service.choose_unit(token, value.code, value.digits, value.revision)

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
