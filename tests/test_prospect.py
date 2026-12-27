from dataclasses import replace
from pathlib import Path

import pytest

from ml.prospect import FIRST, SEEDS, compare, goal, summarize
from ml.verify import Assessment, verify


def test_preregistered_population_and_integer_limits():
    assert FIRST == 2255753998 and len(SEEDS) == 20 and SEEDS[-1] == 2255754017
    values = {
        "n": 1000,
        "known_local": 500,
        "unique_lines": 1000,
        "shown": 600,
        "correct": 540,
        "wrong_beyond": 10,
    }
    assert goal(values)
    for change in ({"unique_lines": 999}, {"shown": 599}, {"correct": 539}, {"wrong_beyond": 11}):
        assert not goal(values | change)


def test_scoring_fails_on_unexpected_change():
    stale = Assessment("first", "seed/line", "load", None, "load")
    current = replace(stale, rule="load")
    assert compare([stale], [current]) == 1
    for new in (
        replace(current, rule="wireless"),
        replace(current, model=None),
        replace(current, line="other"),
        replace(current, phase="after"),
    ):
        with pytest.raises(ValueError):
            compare([stale], [new])
    with pytest.raises(ValueError):
        compare([current], [stale])
    with pytest.raises(ValueError):
        compare([stale], [])


def test_phases_and_seeds_are_separate_and_collection_rejects_real_data():
    first = Assessment("first", "a/line", "load", "load", None)
    after = replace(first, phase="after", rule=None)
    out = summarize([first, after, replace(first, line="b/line"), replace(after, line="b/line")])
    assert out["first"]["rules"]["unique_lines"] == 2
    assert out["first"]["rules"]["correct"] == 2 and out["after"]["rules"]["abstained"] == 2
    with pytest.raises(ValueError, match="симуляций"):
        verify(Path(), "", Path(), Path("blocked"), FIRST, simulation=[])
