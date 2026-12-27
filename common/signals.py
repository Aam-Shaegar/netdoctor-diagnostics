import math
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, hide_input_in_errors=True)


Count = Annotated[int, Field(strict=True, ge=0, le=100_000)]
Time = Annotated[int, Field(strict=True, ge=0, le=604_800_000)]
Fraction = Annotated[float, Field(strict=True, ge=0, le=1)]
Missing = Literal["denied", "unsupported", "no_route", "instrument", "skipped", "budget"]
Health = Literal["up", "down", "unknown"]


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
