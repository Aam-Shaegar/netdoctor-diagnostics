import math
from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import UUID4, BaseModel, ConfigDict, Field, StrictBool, model_validator


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


Count = Annotated[int, Field(strict=True, ge=0, le=100_000)]
Time = Annotated[int, Field(strict=True, ge=0, le=604_800_000)]
Fraction = Annotated[float, Field(strict=True, ge=0, le=1)]
Name = Annotated[str, Field(pattern=r"^[a-z0-9_-]{2,40}$")]
Missing = Literal["denied", "unsupported", "no_route", "instrument", "skipped", "budget"]
Health = Literal["up", "down", "unknown"]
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


class Series(Body):
    attempts: Count
    missed: Count
    loss: Fraction | None
    median_ms: Annotated[float, Field(strict=True, ge=0, le=604_800_000)] | None
    p95_ms: Time | None
    spread_ms: Time | None
    missing: dict[Missing, Annotated[int, Field(strict=True, ge=1, le=100_000)]]

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.missed > self.attempts or (self.loss is None) != (self.attempts == 0):
            raise ValueError("Недопустимые счётчики ответов")
        if self.loss is not None and not math.isclose(
            self.loss, self.missed / self.attempts, abs_tol=1e-12
        ):
            raise ValueError("Доля пропусков расходится со счётчиками")
        for value in (self.median_ms, self.p95_ms, self.spread_ms):
            if (value is None) != (self.attempts == self.missed):
                raise ValueError("Задержка требует хотя бы одного ответа")
        if self.p95_ms is not None and (
            (self.median_ms or 0) > self.p95_ms or (self.spread_ms or 0) > self.p95_ms
        ):
            raise ValueError("Несовместимые показатели задержки")
        return self


class Interval(Body):
    start_ms: Time
    duration_ms: Time
    medium: Literal["wifi", "ethernet", "mobile", "offline", "other"]
    vpn: StrictBool | None
    radio_dbm: Annotated[int, Field(strict=True, ge=-128, le=-1)] | None
    radio_missing: Missing | None
    change: Literal["start", "route", "wake", "resume", "cable", "near", "retest", "after_fix"]
    marks_ms: list[Time] = Field(max_length=30)
    gateway: Series
    alpha: Series
    beta: Series
    dns: Series
    tcp: Series | None = None
    load_failures: Count = 0
    health: list[Health] = Field(min_length=2, max_length=2)
    simultaneous: Fraction | None
    load_bytes: int = Field(strict=True, ge=0, le=1_000_000_000)
    deviation_ms: Time | None

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.radio_dbm is None) == (self.radio_missing is None):
            raise ValueError("Укажите значение сигнала или причину отсутствия")
        if self.radio_dbm is not None and self.medium != "wifi":
            raise ValueError("Сигнал относится только к Wi-Fi")
        end = self.start_ms + self.duration_ms
        if self.marks_ms != sorted(set(self.marks_ms)) or any(
            not self.start_ms <= mark <= end for mark in self.marks_ms
        ):
            raise ValueError("Проверьте время отметок")
        if self.deviation_ms is not None and not self.start_ms <= self.deviation_ms <= end:
            raise ValueError("Отклонение вне интервала")
        samples = {
            s.attempts + sum(s.missing.values())
            for s in (self.gateway, self.alpha, self.beta, self.dns)
        }
        if self.tcp is not None:
            samples.add(self.tcp.attempts + sum(self.tcp.missing.values()))
        if len(samples) != 1 or self.load_failures > max(samples):
            raise ValueError("Серии получены в разных окнах")
        if self.simultaneous is not None and min(self.gateway.attempts, self.alpha.attempts) == 0:
            raise ValueError("Нет сопоставимых измерений")
        return self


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
