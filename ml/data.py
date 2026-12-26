import json
import math
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any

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
    if any(w and (w["vpn"] or "down" in w["health"]) for w in (first, after)):
        raise ValueError("Недопустимый статус наблюдения")
    for w in (first, after):
        if w is None:
            continue
        for key in SIGNALS:
            series = w[key]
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
        if not -127 <= first["radio_dbm"] < 0:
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


def dataset(path: Path | None, seed: int) -> list[Row]:
    if path is None:
        rows = list(synthetic(seed))
    else:
        with path.open(encoding="utf-8") as source:
            rows = [json.loads(line) for line in source if line.strip()]
        if any(row.get("origin") != "partner" for row in rows):
            raise ValueError("Нельзя смешивать источники")
        rows = [r for r in rows if r.get("allowed") is True and r.get("confirmed") is True]
    validate(rows)
    return rows


def validate(rows: list[Row]) -> None:
    seen: dict[tuple[str, str], str] = {}
    periods: dict[str, set[int]] = {k: set() for k in ("train", "calibration", "test")}
    for row in rows:
        split = row["split"]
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
