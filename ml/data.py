import json
import math
import random
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from common.files import protected
from common.signals import Interval

CLASSES = ("device", "wireless", "load", "beyond", "dns", "external")
SIGNALS = ("gateway", "alpha", "beta", "dns")
STATS = ("loss", "median_ms", "p95_ms", "spread_ms")
SCHEMA = "diagnose.v1"
SEED = 3188
Row = dict[str, Any]


def columns(radio: bool) -> list[str]:
    fields = [f"{name}_{key}" for name in SIGNALS for key in STATS]
    fields += ["simultaneous", "wifi", "mobile", "paired", "cable_now"]
    fields += ["change_gateway_loss", "change_alpha_loss", "change_beta_loss"]
    fields += [f"change_{key}_p95_ms" for key in SIGNALS]
    return fields + (["radio_dbm"] if radio else [])


def features(first: Row, after: Row | None = None) -> list[float]:
    if any(
        w and (w["vpn"] or "down" in w["health"] or w["medium"] == "offline")
        for w in (first, after)
    ):
        raise ValueError("Недопустимый статус наблюдения")
    for w in (first, after):
        if w is None:
            continue
        if (
            w["medium"] not in {"wifi", "ethernet", "mobile", "other"}
            or len(w["health"]) != 2
            or set(w["health"]) - {"up", "unknown"}
        ):
            raise ValueError("Недопустимый канал или статус узла")
        for key in SIGNALS:
            series = w[key]
            if (
                any(
                    type(series[k]) is not int
                    for k in ("attempts", "missed", "p95_ms", "spread_ms")
                )
                or any(type(series[k]) not in (float, int) for k in ("loss", "median_ms"))
                or not 0 <= series["spread_ms"] <= series["p95_ms"]
            ):
                raise ValueError("Недопустимое значение серии")
            if not (
                5 <= series["attempts"] <= 86400 and 0 <= series["missed"] < series["attempts"]
            ):
                raise ValueError("Недостаточно измерений")
            if not math.isclose(
                series["loss"], series["missed"] / series["attempts"], abs_tol=1e-6
            ):
                raise ValueError("Счётчики не совпали с долей пропусков")
            if not 0 <= series["median_ms"] <= series["p95_ms"] <= 60000:
                raise ValueError("Нарушен порядок квантилей")
    if type(first["simultaneous"]) not in (int, float) or not 0 <= first["simultaneous"] <= 1:
        raise ValueError("Нет совместного измерения")
    x = [float(first[name][key]) for name in SIGNALS for key in STATS]
    x += [
        first["simultaneous"],
        float(first["medium"] == "wifi"),
        float(first["medium"] == "mobile"),
        float(after is not None),
        float(after is not None and after["medium"] == "ethernet"),
    ]
    x += [after[key]["loss"] - first[key]["loss"] if after else 0.0 for key in SIGNALS[:3]]
    x += [after[key]["p95_ms"] - first[key]["p95_ms"] if after else 0.0 for key in SIGNALS]
    if first["radio_dbm"] is not None:
        if (
            type(first["radio_dbm"]) is not int
            or first["medium"] != "wifi"
            or not -127 <= first["radio_dbm"] < 0
        ):
            raise ValueError("Неверный уровень сигнала")
        x.append(first["radio_dbm"])
    if not all(math.isfinite(v) for v in x):
        raise ValueError("Недопустимое число")
    return x


def series(rng: random.Random, latency: int, rate: float, spread: int) -> Row:
    count = 180
    missed = sum(rng.random() < rate for _ in range(count))
    return {
        "attempts": count,
        "missed": missed,
        "loss": missed / count,
        "median_ms": latency,
        "p95_ms": latency + spread,
        "spread_ms": spread + latency // 3,
        "missing": {},
    }


def window(rng: random.Random, profile: str, *, paired: bool) -> Row:
    wifi = profile == "wireless" or rng.random() < 0.65
    if paired:
        wifi = False
    radio = rng.randint(-84, -65) if profile == "wireless" else rng.randint(-77, -38)
    raw: Row = {
        "medium": "wifi" if wifi else "ethernet",
        "vpn": False,
        "health": ["up", "up"],
        "radio_dbm": radio if wifi and rng.random() < 0.6 else None,
        "start_ms": 180_000 if paired else 0,
        "duration_ms": 180_000,
        "marks_ms": [],
        "change": "cable" if paired else "start",
        "deviation_ms": None,
        "load_bytes": 0,
    }
    raw["radio_missing"] = "denied" if raw["radio_dbm"] is None else None
    depth = rng.uniform(0.06, 0.22)
    for name in SIGNALS:
        local = name == "gateway"
        outer = name in ("alpha", "beta")
        median = rng.randint(1, 10) if local else rng.randint(10, 64)
        spread = rng.randint(3, 35)
        rate = 0.0
        if profile == "wireless" and (local or outer):
            rate = depth
            spread += rng.randint(0, 130)
        if profile == "device":
            rate = depth * rng.uniform(0.3, 1.0)
            median += rng.randint(40, 170)
            spread += rng.randint(60, 170)
        if profile == "load" and (local or outer):
            median += rng.randint(65, 160)
            spread += rng.randint(150, 500)
        if (profile == "beyond" and outer) or (profile == "external" and name == "alpha"):
            rate = depth
            spread += rng.randint(100, 450)
        if profile == "dns" and name == "dns":
            median += rng.randint(180, 400)
            spread += rng.randint(120, 400)
        raw[name] = series(rng, median, rate, spread)
    overlap = min(raw["gateway"]["loss"], raw["alpha"]["loss"])
    raw["simultaneous"] = overlap * (0.9 if profile == "wireless" else rng.uniform(0, 0.5))
    return raw


def synthetic(seed: int = SEED) -> Iterator[Row]:
    rng = random.Random(seed)
    for split, size, date in (("train", 3000, 1), ("calibration", 900, 2), ("test", 1000, 3)):
        for i in range(size):
            cause = CLASSES[i % 3 + 3 * (i % 2)]
            profile = cause if rng.random() < 0.94 else rng.choice(CLASSES)
            if cause == "load" and rng.random() < 0.18:
                profile = "wireless"
            first = window(rng, profile, paired=False)
            fixed = cause == "wireless" and rng.random() < 0.90
            after = window(rng, "steady" if fixed else cause, paired=True)
            yield {
                "origin": "synthetic",
                "split": split,
                "line": f"{split}-{i}",
                "home": f"{split}-house-{i}",
                "event": f"{split}-event-{i}",
                "period": date,
                "operator": "new" if split == "test" else "known",
                "router": f"{split}-{i % 4}",
                "allowed": True,
                "confirmed": False,
                "cause": cause,
                "first": first,
                "after": after,
            }


PARTNER_FIELDS = {
    "origin",
    "study",
    "basis",
    "review_sha256",
    "valid_until",
    "sample",
    "split",
    "line",
    "home",
    "event",
    "period",
    "operator",
    "router",
    "allowed",
    "confirmed",
    "cause",
    "first",
    "after",
}
DIGESTS = {
    "study",
    "basis",
    "review_sha256",
    "sample",
    "line",
    "home",
    "event",
    "operator",
    "router",
}


def validate_partner(row: Row, now: int) -> None:
    if (
        set(row) != PARTNER_FIELDS
        or row["origin"] != "partner"
        or row["allowed"] is not True
        or row["confirmed"] is not True
        or type(row["valid_until"]) is not int
        or row["valid_until"] <= now
        or row["valid_until"] > now + 86400
        or any(
            not isinstance(row[k], str) or not re.fullmatch(r"[a-f0-9]{64}", row[k])
            for k in DIGESTS
        )
    ):
        raise ValueError("Требуется полная запись куратора с действующим разрешением")
    for field in ("first", "after"):
        window = row[field]
        if field == "after" and window is None:
            continue
        interval = Interval.model_validate(window)
        if interval.change not in ({"start"} if field == "first" else {"cable", "near", "retest"}):
            raise ValueError("Нарушена граница вмешательства")
        if (
            window.get("vpn") is not False
            or window.get("health") != ["up", "up"]
            or window.get("load_failures", 0)
        ):
            raise ValueError("Сравнение требует доступных узлов и проверенного канала")
    after = row["after"]
    first = row["first"]
    if after is not None and (
        after["start_ms"] < first["start_ms"] + first["duration_ms"]
        or after["load_bytes"] != first["load_bytes"]
    ):
        raise ValueError("Окна несопоставимы")


def read_partner(path: Path) -> list[Row]:
    rows = []
    for line in protected(path, 128 * 1024 * 1024).splitlines():
        if line.strip():
            row = json.loads(line)
            if not isinstance(row, dict) or row.get("origin") != "partner":
                raise ValueError("Нельзя смешивать источники")
            if row.get("allowed") is True and row.get("confirmed") is True:
                rows.append(row)
    return rows


def dataset(path: Path | None, seed: int) -> list[Row]:
    rows = list(synthetic(seed)) if path is None else read_partner(path)
    validate(rows)
    return rows


def validate(rows: list[Row]) -> None:
    seen: dict[tuple[str, str], str] = {}
    periods: dict[str, set[int]] = {k: set() for k in ("train", "calibration", "test")}
    origins = {row["origin"] for row in rows}
    if len(origins) != 1 or not origins <= {"partner", "synthetic"}:
        raise ValueError("Требуется один источник")
    if "partner" in origins:
        now = int(time.time())
        for row in rows:
            validate_partner(row, now)
        if len({r["study"] for r in rows}) != 1 or len({r["sample"] for r in rows}) != len(rows):
            raise ValueError("Разные исследования или повтор исхода")
    for row in rows:
        split = row["split"]
        if (
            type(row["period"]) is not int
            or row["period"] < 0
            or any(
                not isinstance(row[k], str) or not row[k].strip()
                for k in ("line", "home", "event", "operator", "router")
            )
        ):
            raise ValueError("Неверный период или пустая группа")
        if split not in periods or row["cause"] not in CLASSES or not row["allowed"]:
            raise ValueError("Недопустимый класс, разрешение или выборка")
        periods[split].add(row["period"])
        for identity in ("line", "home", "event"):
            key = identity, row[identity]
            if not key[1] or seen.setdefault(key, split) != split:
                raise ValueError("Группа пересекает границы выборки")
        features(row["first"])
        if row.get("after"):
            features(row["first"], row["after"])
    if not all(periods.values()) or not (
        max(periods["train"]) < min(periods["calibration"])
        and max(periods["calibration"]) < min(periods["test"])
    ):
        raise ValueError("Окна времени пересекаются")
    for identity in ("operator", "router"):
        known = {row[identity] for row in rows if row["split"] != "test"}
        if any(row[identity] in known for row in rows if row["split"] == "test"):
            raise ValueError("Повтор оператора или роутера в отложенной выборке")
