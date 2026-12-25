"""The team check only accepts the team a player is on now."""

import json

import pytest

from evals.run_evals import EVALS_DIR, _team_counts, team_check

ROSTER = json.loads((EVALS_DIR / "roster.json").read_text())
BY_NAME = {p["name"]: p for p in ROSTER["players"]}


@pytest.mark.parametrize(
    ("name", "reported", "expected"),
    [
        ("Cameron Boozer", "Memphis Grizzlies", "match"),
        ("Cameron Boozer", "Duke Blue Devils (College) / Memphis Grizzlies (NBA)", "match"),
        ("Cameron Boozer", "Duke Blue Devils", "past"),
        ("Jordan Pope", "Texas A&M Aggies", "match"),
        ("Jordan Pope", "Texas Longhorns", "past"),
        ("Jordan Pope", None, "missing"),
        ("Jordan Pope", "  ", "missing"),
        ("Xaivian Lee", "Perkiomen School", "mismatch"),
        ("Braden Smith", "Indiana Pacers (Two-Way)", "match"),
        ("Tucker DeVries", "Indiana Hoosiers", "unscored"),
    ],
)
def test_team_check(name, reported, expected):
    assert team_check(BY_NAME[name], reported) == expected


def test_every_current_team_scores_as_right_and_never_as_past():
    for player in ROSTER["players"]:
        assert player["source"].startswith("https://"), player["name"]
        for team in player["current_team"] or []:
            assert team_check(player, team) == "match"
            assert team not in player["past_teams"]


def test_old_runs_are_labelled():
    old = {"team_match": 7, "team_mismatch": 1, "team_missing": 0}
    assert _team_counts(old) == "7 / 1 / 0 (old check)"
    assert _team_counts({**old, "team_past": 2}) == "7 / 2 / 1 / 0"
