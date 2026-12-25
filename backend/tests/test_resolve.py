"""Results resolution: roster identity verdicts, hand-entered CSV results,
all-or-nothing CSV validation, and the unresolved-claims template."""

import csv

import pytest

from db.prediction_log import connect, log_report
from evals.resolve import apply_csv, draft_tier, main, resolve_from_roster, write_template

ROSTER = {
    "verified_as_of": "2026-09-02",
    "players": [
        {"name": "Cameron Boozer", "current_team": ["Duke", "Duke Blue Devils"], "past_teams": []},
        {"name": "Braden Smith", "current_team": ["Purdue"], "past_teams": []},
        {"name": "Jordan Pope", "current_team": ["Texas"], "past_teams": ["Oregon State"]},
    ],
}


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("PREDICTION_LOG_PATH", str(tmp_path / "predictions.db"))
    conn = connect()
    yield conn
    conn.close()


def _log(name, *, player=None, team=None, season=None, draft_round=None, confidence=0.6):
    return log_report(
        {"player_name": player or name, "team": team, "season": season, "confidence": confidence,
         "draft_projection": {"year": 2026, "round": draft_round, "notes": ""}},
        searched_name=name, team_context=None, model="m", prompt_version="p",
        source_fetches=[], validation_issues=[],
    )


def _results(conn):
    return {(r["prediction_id"], r["claim"]): r for r in conn.execute("SELECT * FROM results")}


def _write_csv(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["prediction_id", "claim", "actual", "hit"])
        writer.writeheader()
        writer.writerows(rows)


def test_draft_tier_accepts_picks_and_tier_names():
    assert draft_tier("3") == "lottery"
    assert draft_tier("15") == "late first"
    assert draft_tier("Second Round") == "second"
    assert draft_tier("Undrafted") == "undrafted"
    assert draft_tier("61") is None
    assert draft_tier("Too Early To Project") is None


def test_roster_identity_verdicts(db):
    hit = _log("Cameron Boozer", team="Duke Blue Devils", season="2025-26")
    stale = _log("Cameron Boozer", team="Troy", season="1994-95")  # the real scraper bug
    wrong = _log("Cameron Boozer", player="Carlos Boozer", team="Duke")
    review = _log("Braden Smith", team="Indiana Pacers")
    no_team = _log("Jordan Pope", season="2025-26")
    not_on_roster = _log("Somebody Else", team="Duke")

    outcome = resolve_from_roster(db, ROSTER)
    results = _results(db)

    assert results[(hit, "identity")]["hit"] == 1
    assert results[(stale, "identity")]["hit"] == 0
    assert results[(wrong, "identity")]["hit"] == 0
    # Unknowns stay unresolved instead of becoming misses.
    for pid in (review, no_team, not_on_roster):
        assert (pid, "identity") not in results
    assert [pid for pid, *_ in outcome["review"]] == [review]
    assert outcome["no_claim"] == 1


def test_csv_computes_and_overrides_and_beats_roster(db, tmp_path):
    drafted = _log("Cameron Boozer", team="Duke", season="2025-26", draft_round="Lottery")
    reviewed = _log("Braden Smith", team="Indiana Pacers")
    resolve_from_roster(db, ROSTER)  # auto-marks drafted's identity a hit

    path = tmp_path / "results.csv"
    _write_csv(path, [
        {"prediction_id": drafted, "claim": "draft", "actual": "16", "hit": ""},
        {"prediction_id": reviewed, "claim": "identity", "actual": "Indiana Pacers", "hit": ""},
        {"prediction_id": drafted, "claim": "identity", "actual": "", "hit": "miss"},
        {"prediction_id": drafted, "claim": "draft", "actual": "", "hit": ""},  # blank: skipped
    ])
    applied, errors = apply_csv(db, path)
    resolve_from_roster(db, ROSTER)  # must not overwrite the hand entry

    assert errors == [] and applied == 3
    results = _results(db)
    assert results[(drafted, "draft")]["hit"] == 0  # pick 16 is late first, not lottery
    assert results[(drafted, "draft")]["actual"] == "16"
    assert results[(reviewed, "identity")]["hit"] == 1
    assert results[(drafted, "identity")]["hit"] == 0
    assert results[(drafted, "identity")]["result_source"] == "csv results.csv"


def test_invalid_csv_row_writes_nothing(db, tmp_path):
    pid = _log("Cameron Boozer", team="Duke", draft_round="Lottery")
    path = tmp_path / "bad.csv"
    _write_csv(path, [
        {"prediction_id": pid, "claim": "draft", "actual": "5", "hit": ""},
        {"prediction_id": 999, "claim": "draft", "actual": "5", "hit": ""},
        {"prediction_id": pid, "claim": "identity", "actual": "Duke", "hit": "yes"},
    ])
    assert main(["--csv", str(path), "--roster", str(tmp_path / "missing.json")]) == 1

    applied, errors = apply_csv(db, path)
    assert applied == 0
    assert len(errors) == 2
    assert _results(db) == {}


def test_template_lists_only_claims_that_can_be_scored(db, tmp_path):
    scoreable = _log("Cameron Boozer", team="Duke", draft_round="Late First")
    _log("Jordan Pope", draft_round="Too Early To Project")  # no team, abstained on draft

    path = tmp_path / "todo.csv"
    assert write_template(db, path) == 2
    with path.open() as f:
        rows = list(csv.DictReader(f))
    assert {(int(r["prediction_id"]), r["claim"]) for r in rows} == {
        (scoreable, "identity"), (scoreable, "draft"),
    }
