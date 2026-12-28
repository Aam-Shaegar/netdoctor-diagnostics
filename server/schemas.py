from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import UUID4, Field, StrictBool, model_validator

from common.signals import Body, Fraction, Interval

Name = Annotated[str, Field(pattern=r"^[a-z0-9_-]{2,40}$")]
Cause = Literal["device", "wireless", "load", "beyond", "dns", "external"]


class Credentials(Body):
    organization: Name
    login: Name
    credential: str = Field(pattern=r"^[A-Za-z0-9_-]{40,64}$")
    otp: str | None = Field(default=None, pattern=r"^[0-9]{6}$")


class NewCase(Body):
    reference: str = Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")
    line: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class LinkRequest(Body):
    case_id: UUID4
    seconds: int = Field(strict=True, ge=30, le=600, default=600)


class Permission(Body):
    support: StrictBool
    training: StrictBool
    expires_ms: int = Field(strict=True, ge=0, le=4_102_444_800_000)

    def deadline(self) -> datetime:
        return datetime.fromtimestamp(self.expires_ms / 1000, UTC)


class Advice(Body):
    cause: Cause | None
    action: Literal[
        "connect",
        "compare",
        "move_near",
        "repeat",
        "check_line",
        "check_name",
        "pause_load",
        "observe",
    ]
    evidence: Literal[
        "disabled",
        "offline",
        "instrument_down",
        "gateway_silent",
        "cable_stable",
        "local_loss",
        "name_slow",
        "multiple_slow",
        "one_slow",
        "vpn",
        "insufficient",
        "no_deviation",
        "load",
    ]
    model: Annotated[str, Field(pattern=r"^gb[0-9]{1,4}-[a-f0-9]{16}$")] | None
    confidence: Fraction | None

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.model is None) != (self.confidence is None):
            raise ValueError("Численная уверенность требует версии модели")
        return self


class Summary(Body):
    session: UUID4
    hour_utc: int = Field(strict=True, ge=0, le=1_139_568)
    symptom: Literal["call", "slow", "disconnect"]
    schema_id: Literal["diagnose.v1"] = Field(alias="schema")
    rules: Annotated[str, Field(pattern=r"^rules\.v[1-9][0-9]{0,3}$")] | None = None
    intervals: list[Interval] = Field(min_length=1, max_length=32)
    first: Advice
    refined: Advice | None

    @model_validator(mode="after")
    def consistent(self) -> Self:
        end = 0
        for index, window in enumerate(self.intervals):
            if window.start_ms < end or (window.change == "start") != (index == 0):
                raise ValueError("Нарушена последовательность интервалов")
            end = window.start_ms + window.duration_ms
        if (len(self.intervals) == 1) != (self.refined is None):
            raise ValueError("Повторная гипотеза требует сравнения")
        return self


class Envelope(Body):
    key: UUID4
    code: str = Field(pattern=r"^[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{12}$")
    permission: Permission
    summary: Summary
    revoke_key: str = Field(pattern=r"^[a-f0-9]{64}$")


Minor = Annotated[int, Field(strict=True, ge=0, le=1_000_000_000)]


class ServiceTerms(Body):
    grant_seconds: int = Field(strict=True, ge=30, le=600)
    report_days: int = Field(strict=True, ge=1, le=14)
    monthly_cap: int = Field(strict=True, ge=0, le=10_000_000)
    setup_minor: Minor
    line_minor: Minor
    minute_minor: Minor
    visit_minor: Minor


class OutcomeRequest(Body):
    version: int = Field(strict=True, ge=1, le=2_000_000_000)
    decision: Literal["note", "escalate", "close", "cancel"]
    line_result: Literal["unknown", "normal", "fault", "unavailable"]
    resolution: Literal[
        "unknown",
        "device_updated",
        "router_moved",
        "load_stopped",
        "line_repaired",
        "dns_restored",
        "service_restored",
    ] = "unknown"
    evidence: Literal["unknown", "reported", "engineer"] = "unknown"
    before_id: UUID4 | None = None
    after_id: UUID4 | None = None
    customer_confirmed: StrictBool = False
    minutes: int = Field(strict=True, ge=0, le=1440)
    visit: StrictBool = False
    infrastructure_minor: Minor = 0
    install_minor: Minor = 0
