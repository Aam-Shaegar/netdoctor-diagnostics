from collections import defaultdict

import numpy as np
from scipy.special import softmax

from .data import CLASSES

THRESHOLD = 0.90
TOLERANCE = 1e-5


def temperature(logits: np.ndarray, truth: np.ndarray) -> float:
    def loss(value: float) -> float:
        p = softmax(logits / value, axis=1)
        return float(-np.log(np.clip(p[np.arange(len(truth)), truth], 1e-12, 1)).mean())

    return float(min(np.linspace(0.5, 4.0, 141), key=loss))


def metrics(truth: list[str], predicted: list[str | None], groups: list[str]) -> dict[str, object]:
    if not truth or not (len(truth) == len(predicted) == len(groups)):
        raise ValueError("Неполная контрольная выборка")
    counts: defaultdict[str, np.ndarray] = defaultdict(lambda: np.zeros(5, dtype=int))
    for label, guess, group in zip(truth, predicted, groups, strict=True):
        local = label in CLASSES[:3]
        counts[group] += [1, guess is not None, label == guess, local, local and guess == "beyond"]
    values = np.stack(list(counts.values()))
    rng = np.random.default_rng(42)
    trials = np.stack(
        [values[rng.integers(len(values), size=len(values))].sum(0) for _ in range(500)]
    )
    total, shown, correct, local_count, wrong = map(int, values.sum(0))

    def ratio(a: int, b: int) -> dict[str, object]:
        valid = trials[:, b] > 0
        if not valid.any():
            return {"value": None, "ci95": None}
        sample = trials[valid, a] / trials[valid, b]
        return {
            "value": float(values[:, a].sum() / values[:, b].sum()),
            "ci95": np.quantile(sample, [0.025, 0.975]).tolist(),
        }

    return {
        "n": total,
        "unique_lines": len(counts),
        "shown": shown,
        "abstained": total - shown,
        "correct": correct,
        "known_local": local_count,
        "wrong_beyond": wrong,
        "precision_when_shown": ratio(2, 1),
        "coverage": ratio(1, 0),
        "false_provider": ratio(4, 3),
        "recall": {
            cls: sum(t == p == cls for t, p in zip(truth, predicted, strict=True))
            / truth.count(cls)
            for cls in CLASSES
            if truth.count(cls)
        },
    }
