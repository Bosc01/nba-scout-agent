"""Calibration report: bucket edges, hit rate, gap, and Brier score against
hand-computed values, plus the empty case and one end-to-end run."""

import pytest

from db.prediction_log import connect, log_report
from evals.calibration import bucket_label, calibration, format_report, main


@pytest.mark.parametrize(
    ("confidence", "label"),
    [(0.15, "under 50"), (0.4999, "under 50"), (0.5, "50-59"), (0.57, "50-59"),
     (0.599, "50-59"), (0.6, "60-69"), (0.7, "70-79"), (0.8, "80+"), (1.0, "80+")],
)
def test_bucket_edges(confidence, label):
    assert bucket_label(confidence) == label


def test_hand_computed_values():
    result = calibration([(0.55, 1), (0.55, 0), (0.85, 1), (0.85, 1)])
    by_label = {b["label"]: b for b in result["buckets"]}

    assert by_label["50-59"]["n"] == 2
    assert by_label["50-59"]["hit_rate"] == 0.5
    assert by_label["50-59"]["gap"] == pytest.approx(0.05)
    assert by_label["80+"]["gap"] == pytest.approx(-0.15)
    assert by_label["60-69"]["n"] == 0
    assert result["hit_rate"] == 0.75
    # (0.45^2 + 0.55^2 + 0.15^2 + 0.15^2) / 4
    assert result["brier"] == pytest.approx(0.1375)
    assert result["brier_base_rate"] == pytest.approx(0.1875)


def test_empty_says_so_instead_of_printing_zeros():
    text = format_report("draft", calibration([]))
    assert "no resolved claims yet" in text
    assert "0.0%" not in text


def test_main_reads_resolved_claims_only(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PREDICTION_LOG_PATH", str(tmp_path / "predictions.db"))
    ids = [
        log_report({"player_name": "P", "confidence": c}, searched_name="P", team_context=None,
                   model="m", prompt_version="p", source_fetches=[], validation_issues=[])
        for c in (0.72, 0.74, 0.9)
    ]
    conn = connect()
    with conn:
        conn.executemany(
            "INSERT INTO results (prediction_id, claim, actual, hit, result_source, resolved_at)"
            " VALUES (?, 'identity', NULL, ?, 'test', 'now')",
            [(ids[0], 1), (ids[1], 0)],  # ids[2] stays unresolved
        )
    conn.close()

    assert main() == 0
    out = capsys.readouterr().out
    assert "identity: 2 resolved claims" in out
    assert "70-79" in out and "50.0%" in out
    assert "draft: no resolved claims yet" in out
