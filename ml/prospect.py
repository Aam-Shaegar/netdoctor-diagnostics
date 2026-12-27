import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import onnxruntime as rt

from .quality import TOLERANCE, metrics
from .verify import Assessment, verify

FIRST = int("8674130e", 16)
SEEDS = range(FIRST, FIRST + 20)
EARLIER = 1347576930
BASE = "rules.v4"
CANDIDATE = "rules.v5"
Result = dict[str, Any]


def goal(data: Result) -> bool:
    n, shown = data["n"], data["shown"]
    return bool(
        n > 0
        and data["known_local"] > 0
        and data["unique_lines"] == n
        and shown * 100 >= 60 * n
        and data["correct"] * 100 >= 90 * shown
        and data["wrong_beyond"] * 100 <= 2 * data["known_local"]
    )


def compare(baseline: list[Assessment], candidate: list[Assessment]) -> int:
    changed = 0
    for old, new in zip(baseline, candidate, strict=True):
        if (old.phase, old.line, old.label, old.model) != (
            new.phase,
            new.line,
            new.label,
            new.model,
        ):
            raise ValueError("Разные входы или теневая модель")
        if old.rule != new.rule:
            if old.rule is not None or new.rule != "load":
                raise ValueError("Различие за пределами проверяемой гипотезы")
            if new.phase == "first":
                changed += 1
    return changed


def summarize(rows: list[Assessment]) -> Result:
    report = {}
    for phase in ("first", "after"):
        batch = [item for item in rows if item.phase == phase]
        truth = [item.label for item in batch]
        groups = [item.line for item in batch]
        report[phase] = {
            "rules": metrics(truth, [item.rule for item in batch], groups),
            "model": metrics(truth, [item.model for item in batch], groups),
        }
    return report


def series(
    bundle: Path, public: str, old: Path, current: Path, seed: int
) -> tuple[Result, list[Assessment], list[Assessment]]:
    baseline: list[Assessment] = []
    candidate: list[Assessment] = []
    a = verify(bundle, public, old, None, seed, simulation=baseline)
    b = verify(bundle, public, current, None, seed, simulation=candidate)
    if (
        a["ruleset"] != BASE
        or b["ruleset"] != CANDIDATE
        or any(a[key] != b[key] for key in ("input_sha256", "version", "pairs", "data_seed"))
    ):
        raise ValueError("Не совпали версии правил или наборы")
    for run in (a, b):
        score = run["first"]["rules"]
        if (
            run["origin"] != "synthetic"
            or run["pairs"] != 2002
            or run["max_abs_error"] > TOLERANCE
            or score["known_local"] != 500
            or score["n"] != 1000
            or score["unique_lines"] != 1000
        ):
            raise ValueError("Нарушена размерность или точность сверки")
    row: Result = {
        "seed": seed,
        "input_sha256": b["input_sha256"],
        "model_version": b["version"],
        "pairs_per_build": b["pairs"],
        "max_abs_error": max(a["max_abs_error"], b["max_abs_error"]),
        "first_new_hypotheses": compare(baseline, candidate),
    }
    for key, report in ((BASE, a), (CANDIDATE, b)):
        row[key] = {
            "goal": goal(report["first"]["rules"]),
            "first": report["first"]["rules"],
            "after": report["after"]["rules"],
            "duration_us_p95": report["duration_us_p95"],
        }
    row["shadow"] = {phase: b[phase]["model"] for phase in ("first", "after")}
    return row, baseline, candidate


def run(bundle: Path, public: Path, old: Path, current: Path, dest: Path) -> None:
    rt.disable_telemetry_events()
    key = public.read_text().strip()
    if old.samefile(current):
        raise ValueError("Нужны два отдельных исполняемых файла")
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    outcomes = []
    previous: list[Assessment] = []
    following: list[Assessment] = []
    hashes = set()
    for seed in (*SEEDS, EARLIER):
        row, before, after = series(bundle, key, old, current, seed)
        if row["input_sha256"] in hashes:
            raise ValueError("Повтор набора")
        hashes.add(row["input_sha256"])
        save(dest / f"{seed}.json", row)
        scored = row[CANDIDATE]["first"]
        print(seed, scored["correct"], scored["shown"], scored["wrong_beyond"], flush=True)
        if seed != EARLIER:
            outcomes.append(row)
            previous.extend(before)
            following.extend(after)
    rollup: Result = {
        "origin": "synthetic",
        "primary": FIRST,
        "replications": list(SEEDS)[1:],
        "retrospective_excluded": EARLIER,
        "model_version": outcomes[0]["model_version"],
        "max_abs_error": max(r["max_abs_error"] for r in outcomes),
        "pairs_per_build": sum(r["pairs_per_build"] for r in outcomes),
        "primary_results": outcomes[0],
        "first_new_hypotheses": sum(r["first_new_hypotheses"] for r in outcomes),
    }
    for name, file, samples in ((BASE, old, previous), (CANDIDATE, current, following)):
        report = summarize(samples)
        summary = report["first"]["rules"]
        if summary["unique_lines"] != len(SEEDS) * 1000:
            raise ValueError("Не совпало число разных линий")
        rollup[name] = {
            "binary_sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
            "successful_batches": sum(1 for r in outcomes if r[name]["goal"]),
            "combined_goal": goal(summary),
            **report,
        }
    save(dest / "summary.json", rollup)


def save(path: Path, data: Result) -> None:
    with path.open("x", encoding="utf-8") as file:
        json.dump(data, file, indent=2, sort_keys=True, allow_nan=False)
        file.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Сравнить rules.v4 и rules.v5 по плану ND-09")
    for arg in ("bundle", "public", "baseline", "candidate", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    inputs = parser.parse_args()
    run(inputs.bundle, inputs.public, inputs.baseline, inputs.candidate, inputs.out)
