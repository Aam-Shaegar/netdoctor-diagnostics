import argparse
import hashlib
import json
import platform
import time
from datetime import UTC, date, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as rt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from scipy.special import softmax
from sklearn.ensemble import GradientBoostingClassifier

from common.files import protected

from .data import CLASSES, SCHEMA, SEED, Row, columns, dataset, features, validate
from .export import export
from .quality import THRESHOLD, TOLERANCE, metrics, temperature


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def data_digest(rows: list[Row]) -> str:
    stable = [
        {k: v for k, v in row.items() if k not in {"review_sha256", "valid_until"}} for row in rows
    ]
    return hashlib.sha256(canonical(stable)).hexdigest()


def matrix(rows: list[Row]) -> tuple[np.ndarray, np.ndarray]:
    x = []
    y = []
    for row in rows:
        x.append(features(row["first"]))
        y.append(CLASSES.index(row["cause"]))
        if row.get("after"):
            x.append(features(row["first"], row["after"]))
            y.append(CLASSES.index(row["cause"]))
    return np.array(x, dtype=np.float32), np.array(y)


def variant(rows: list[Row], radio: bool, seed: int, dest: Path) -> tuple[Row, Row, Row]:
    name = "radio" if radio else "basic"
    subset = [r for r in rows if (r["first"]["radio_dbm"] is not None) == radio]
    train = [r for r in subset if r["split"] == "train"]
    calibrate = [r for r in subset if r["split"] == "calibration"]
    test = [r for r in subset if r["split"] == "test"]
    if any({r["cause"] for r in group} != set(CLASSES) for group in (train, calibrate, test)):
        raise ValueError("Не все классы представлены в сегменте")
    model = GradientBoostingClassifier(
        init="zero",
        n_estimators=32,
        max_depth=2,
        learning_rate=0.1,
        min_samples_leaf=10,
        random_state=seed,
        loss="log_loss",
    )
    x_train, y_train = matrix(train)
    model.fit(x_train, y_train)
    x_cal, y_cal = matrix(calibrate)
    temp = temperature(model.decision_function(x_cal), y_cal)
    body = export(model, len(columns(radio)))
    options = rt.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    session = rt.InferenceSession(body, options, providers=["CPUExecutionProvider"])
    details: Row = {}
    outputs: Row = {}
    for stage in ("first", "after"):
        group = [r for r in test if r.get(stage)]
        if not group:
            continue
        x = np.array(
            [features(r["first"], r["after"] if stage == "after" else None) for r in group],
            dtype=np.float32,
        )
        ref = softmax(model.decision_function(x) / temp, axis=1)
        onnx_prob = np.stack(
            [softmax(session.run(None, {"x": obs[None, :]})[0][0] / temp) for obs in x]
        )
        delta = float(np.abs(ref - onnx_prob).max())
        if delta > TOLERANCE or (ref.argmax(1) != onnx_prob.argmax(1)).any():
            raise ValueError(f"Расхождение ONNX {delta}")
        shown = [CLASSES[int(v.argmax())] if v.max() >= THRESHOLD else None for v in ref]
        truth = [row["cause"] for row in group]
        lines = [row["line"] for row in group]
        details[stage] = metrics(truth, shown, lines) | {"max_abs_error": delta}
        outputs[stage] = list(zip(truth, shown, lines, ref.tolist(), strict=True))
    (dest / f"{name}.onnx").write_bytes(body)
    spec = {
        "features": columns(radio),
        "sha256": hashlib.sha256(body).hexdigest(),
        "temperature": temp,
    }
    return spec, details, outputs


def train(dest: Path, source: Path | None, key_file: Path | None, expires: date, seed: int) -> None:
    started = time.monotonic()
    cpu = time.process_time()
    if source and not key_file:
        raise ValueError("Для партнёрской выборки обязателен ключ реестра")
    key = (
        Ed25519PrivateKey.from_private_bytes(protected(key_file, 32))
        if key_file
        else Ed25519PrivateKey.generate()
    )
    rows = dataset(source, seed)
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    digest = data_digest(rows)
    results: Row = {}
    versions: Row = {}
    combined: Row = {"first": [], "after": []}
    for radio, name in [(False, "basic"), (True, "radio")]:
        spec, segment, outputs = variant(rows, radio, seed, dest)
        versions[name] = spec
        results[name] = segment
        for stage, batch in outputs.items():
            combined[stage].extend(batch)
    if source:
        validate(rows)
    until = int(datetime.combine(expires, datetime.min.time(), tzinfo=UTC).timestamp() * 1000)
    manifest = {
        "schema": SCHEMA,
        "classes": CLASSES,
        "expires_ms": until,
        "allowed_clients": ["0.1.0", "0.2.0"],
        "shadow": True,
        "origin": "partner" if source else "synthetic",
        "seed": seed,
        "data_sha256": digest,
        "threshold": THRESHOLD,
        "variants": versions,
    }
    manifest["version"] = "gb1-" + hashlib.sha256(canonical(manifest)).hexdigest()[:16]
    content = canonical(manifest)
    (dest / "manifest.json").write_bytes(content)
    (dest / "manifest.sig").write_bytes(key.sign(content))
    (dest / "public.hex").write_text(key.public_key().public_bytes_raw().hex())
    for stage, items in combined.items():
        if items:
            truth, shown, lines, _ = zip(*items, strict=True)
            results[stage] = metrics(list(truth), list(shown), list(lines))
    report = {
        "origin": manifest["origin"],
        "version": manifest["version"],
        "environment": [platform.machine(), platform.system(), platform.python_version()],
        "elapsed_seconds": time.monotonic() - started,
        "cpu_seconds": time.process_time() - cpu,
        "model_bytes": sum((dest / f"{name}.onnx").stat().st_size for name in versions),
        "dependencies": {
            name: version(name)
            for name in (
                "numpy",
                "scipy",
                "scikit-learn",
                "onnx",
                "onnxruntime",
                "cryptography",
                "pydantic",
            )
        },
        "data_sha256": digest,
        "seed": seed,
        "review_batches": sorted({r["review_sha256"] for r in rows if source}),
        "split_sizes": {
            part: sum(r["split"] == part for r in rows) for part in ("train", "calibration", "test")
        },
        "evaluation": results,
    }
    (dest / "evaluation.json").write_text(json.dumps(report, indent=2))
    print(manifest["version"], manifest["origin"], json.dumps(results["first"], sort_keys=True))


def main() -> None:
    rt.disable_telemetry_events()
    parser = argparse.ArgumentParser()
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--key-file", type=Path)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument(
        "--expires", type=date.fromisoformat, default=datetime.now(UTC).date() + timedelta(days=90)
    )
    args = parser.parse_args()
    try:
        train(args.dest, args.dataset, args.key_file, args.expires, args.seed)
    except (ValueError, TypeError, KeyError, OSError):
        raise SystemExit(
            "Ошибка подготовки кандидата. Проверьте согласия, выборки, происхождение, ключ и новый каталог"
        ) from None


if __name__ == "__main__":
    main()
