from copy import deepcopy

import pytest

from ml.data import SEED, columns, features, synthetic, validate
from ml.quality import metrics


@pytest.fixture(scope="module")
def records():
    return list(synthetic(SEED))


def test_nd09_no_group_leak_or_future_fields(records):
    validate(records)
    test = [r for r in records if r["split"] == "test"]
    assert len({r["line"] for r in test}) == 1000
    assert sum(r["cause"] in {"device", "wireless", "load"} for r in test) == 500
    row = deepcopy(test[0])
    x = features(row["first"])
    row["after"] = {}
    row["cause"] = "unknown"
    row["first"]["future_resolution"] = "unknown"
    assert features(row["first"]) == x
    for field in ("line", "event", "home", "router", "operator"):
        changed = dict(records[-1])
        changed[field] = records[0][field]
        with pytest.raises(ValueError):
            validate([*records[:-1], changed])


def test_nd04_inputs_are_mask_specific(records):
    sample = deepcopy(records[0]["first"])
    sample["medium"] = "wifi"
    sample["radio_dbm"] = None
    basic = features(sample)
    assert len(basic) == len(columns(False))
    sample["radio_dbm"] = -72
    assert features(sample) == [*basic, -72]
    assert len(features(sample)) == len(columns(True))
    sample["medium"] = "ethernet"
    with pytest.raises(ValueError):
        features(sample)
    sample["medium"] = "wifi"
    sample["radio_dbm"] = 0
    with pytest.raises(ValueError):
        features(sample)
    sample["gateway"]["attempts"] = 0
    with pytest.raises(ValueError):
        features(sample)


def test_metrics_dont_treat_abstention_as_success():
    score = metrics(["device", "load", "beyond"], ["beyond", None, "beyond"], ["a", "a", "b"])
    assert score["unique_lines"] == 2
    assert score["shown"] == 2
    assert score["wrong_beyond"] == 1
    assert score["correct"] == 1
    assert score["abstained"] == 1
    assert metrics(["device"], [None], ["a"])["precision_when_shown"]["value"] is None
