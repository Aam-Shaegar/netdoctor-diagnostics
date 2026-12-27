import argparse
import hashlib
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import onnxruntime as rt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from scipy.special import softmax

from .data import CLASSES, Row, dataset, features
from .quality import THRESHOLD, TOLERANCE, metrics
from .train import data_digest


@dataclass(frozen=True)
class Assessment:
    phase: str
    line: str
    label: str
    rule: str | None
    model: str | None


def verify(
    bundle: Path,
    public: str,
    binary: Path,
    source: Path | None,
    stress_seed: int | None = None,
    *,
    simulation: list[Assessment] | None = None,
) -> Row:
    if simulation is not None and (source is not None or stress_seed is None):
        raise ValueError("Поэпизодное сравнение разрешено только для симуляций")
    body = (bundle / "manifest.json").read_bytes()
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(public)).verify(
        (bundle / "manifest.sig").read_bytes(), body
    )
    manifest = json.loads(body)
    rows = dataset(source, manifest["seed"])
    if manifest["origin"] != rows[0]["origin"] or manifest["data_sha256"] != data_digest(rows):
        raise ValueError("Набор отличается от зафиксированной версии")
    if stress_seed is not None:
        if (
            manifest["origin"] != "synthetic"
            or stress_seed == manifest["seed"]
            or source is not None
        ):
            raise ValueError("Нужен новый seed искусственного набора")
        rows = dataset(None, stress_seed)
    test = [r for r in rows if r["split"] == "test"]
    pairs = [
        {"first": r["first"], "after": r["after"] if stage else None}
        for stage in (False, True)
        for r in test
        if not stage or r.get("after")
    ]
    text = "\n".join(map(json.dumps, pairs))
    result = subprocess.run(
        [binary, bundle, public],
        input=text,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    records = [json.loads(s) for s in result.stdout.splitlines()]
    e8 = [records[0], records[2]]
    outputs = [records[1], records[3]] + records[4:]
    options = rt.SessionOptions()
    options.intra_op_num_threads = 1
    graphs = {}
    for name in ("basic", "radio"):
        model = (bundle / f"{name}.onnx").read_bytes()
        if hashlib.sha256(model).hexdigest() != manifest["variants"][name]["sha256"]:
            raise ValueError("Контрольная сумма графа не совпала")
        graphs[name] = rt.InferenceSession(model, options, providers=["CPUExecutionProvider"])
    delta = 0.0
    for pair, row in zip(e8 + pairs, outputs, strict=True):
        name = "radio" if pair["first"]["radio_dbm"] is not None else "basic"
        x = np.asarray(features(pair["first"], pair["after"]), dtype=np.float32)
        np.testing.assert_array_equal(x, np.asarray(row["features"], dtype=np.float32))
        expected = softmax(
            graphs[name].run(None, {"x": x[None, :]})[0][0]
            / manifest["variants"][name]["temperature"]
        )
        scores = np.asarray(row["p"])
        if (
            scores.shape != (len(CLASSES),)
            or not np.isfinite(scores).all()
            or not np.isfinite(expected).all()
            or not np.isclose(scores.sum(), 1.0, atol=TOLERANCE, rtol=0.0)
            or (scores < 0).any()
            or (scores > 1).any()
        ):
            raise ValueError("Недопустимый вектор вероятностей")
        delta = max(delta, float(abs(expected - scores).max()))
        if delta > TOLERANCE or scores.argmax() != expected.argmax():
            raise ValueError(f"Расхождение Rust и Python {delta}")
    for index, action in enumerate(("compare", "move_near")):
        decision = outputs[index]["rules"]
        if decision["action"] != action or decision["cause"] != "wireless":
            raise ValueError("Неверное действие в E8")
    if len({r["ruleset"] for r in outputs}) != 1:
        raise ValueError("Во время оценки изменились правила")
    summary: Row = {
        "origin": manifest["origin"],
        "ruleset": outputs[0]["ruleset"],
        "set": "independent_simulation" if stress_seed is not None else "fixed",
        "data_seed": stress_seed if stress_seed is not None else manifest["seed"],
        "input_sha256": data_digest(test),
        "version": manifest["version"],
        "pairs": len(outputs),
        "max_abs_error": delta,
        "duration_us_p95": float(np.percentile([r["us"] for r in outputs], 95)),
        "e8": outputs[:2],
    }
    for phase in ("first", "after"):
        batch = outputs[2 : 2 + len(test)] if phase == "first" else outputs[2 + len(test) :]
        if not batch:
            continue
        labels = [r for r in test if r.get(phase)]
        truth = [r["cause"] for r in labels]
        lines = [r["line"] for r in labels]
        predicted = [
            CLASSES[int(np.argmax(v["p"]))] if max(v["p"]) >= THRESHOLD else None for v in batch
        ]
        if simulation is not None:
            simulation.extend(
                Assessment(phase, f"{stress_seed}/{line}", label, output["rules"]["cause"], guess)
                for line, label, output, guess in zip(lines, truth, batch, predicted, strict=True)
            )
        summary[phase] = {
            "rules": metrics(truth, [v["rules"]["cause"] for v in batch], lines),
            "model": metrics(truth, predicted, lines),
        }
    return summary


def main() -> None:
    rt.disable_telemetry_events()
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--public", type=Path, required=True)
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--stress-seed", type=int)
    args = parser.parse_args()
    default = Path(os.environ.get("CARGO_TARGET_DIR", "target")) / "debug/examples/evaluate"
    if sys.platform == "win32":
        default = default.with_suffix(".exe")
    try:
        report = verify(
            args.bundle,
            args.public.read_text().strip(),
            args.binary or default,
            args.dataset,
            args.stress_seed,
        )
    except (ValueError, TypeError, KeyError, OSError):
        raise SystemExit(
            "Сверка не выполнена. Проверьте подпись, выборку, сроки согласий и совместимость комплекта"
        ) from None
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
