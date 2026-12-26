from typing import Any

from ..domain import Observation


def quality(window: dict[str, Any], node: str) -> str:
    health = window["health"][0 if node == "alpha" else 1]
    if health == "down":
        return "instrument"
    local = window["gateway"]
    point = window[node]
    if (
        health != "up"
        or window["vpn"] is not False
        or local["attempts"] < 5
        or local["missed"]
        or local["p95_ms"] > 250
        or point["attempts"] < 5
    ):
        return "unknown"
    if point["loss"] >= 0.05 or point["p95_ms"] is None or point["p95_ms"] > 250:
        return "impaired"
    if point["missed"]:
        return "unknown"
    return "normal"


def observe(summary: dict[str, Any]) -> Observation:
    first = summary["intervals"][0]
    return Observation(
        summary["hour_utc"],
        summary["first"]["cause"] is None,
        quality(first, "alpha"),
        quality(first, "beta"),
    )
