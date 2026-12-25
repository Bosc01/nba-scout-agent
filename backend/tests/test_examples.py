"""The reports and scores on the home page come from saved eval runs."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SAVED = json.loads((ROOT / "frontend/src/data/examples.json").read_text(encoding="utf-8"))


def _run(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("example", SAVED["examples"], ids=lambda e: e["name"])
def test_an_example_matches_its_row(example):
    row = next(r for r in _run(SAVED["result_file"])["rows"] if r["name"] == example["name"])
    report = example["report"]
    assert (report["team"], report["season"], report["confidence"], example["seconds"]) == (
        row["reported_team"], row["season"], row["confidence"], row["latency_s"]
    )
    assert row["team"] == "match" and row["wrong_player"] is False


def test_the_scores_match_their_run():
    test = dict(SAVED["test"])
    summary = _run(test.pop("result_file"))["summary"]
    assert test == {key: summary[key] for key in test}
