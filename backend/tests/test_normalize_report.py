"""Test 7: _normalize_report with empty input, with percentages already in
0-1 form, and with pts/fga/fta present to check the TS% derivation."""

import pytest

from agents.scout import ScoutAgent, names_player


def _agent() -> ScoutAgent:
    return ScoutAgent()


def test_empty_raw_report_produces_null_defaults():
    report = _agent()._normalize_report({}, "Test Player", set())
    assert report["player_name"] == "Test Player"
    assert report["confidence"] == 0.0
    assert report["stats"]["pts"] is None
    assert report["advanced"]["ts_pct"] is None
    assert report["strengths"] == []
    assert report["sources"] == []
    assert report["season"] is None


def test_percentages_in_decimal_form_pass_through_unchanged():
    raw = {"stats": {"fg_pct": 0.468, "three_pct": 0.372, "ft_pct": 0.84}}
    report = _agent()._normalize_report(raw, "Test Player", set())
    assert report["stats"]["fg_pct"] == 0.468
    assert report["stats"]["three_pct"] == 0.372
    assert report["stats"]["ft_pct"] == 0.84


def test_ts_pct_derived_from_attempts():
    # TS% = PTS / (2 * (FGA + 0.44 * FTA)) = 13.1 / (2 * 11.732) = 0.558
    raw = {"stats": {"pts": 13.1, "fga": 10.5, "fta": 2.8}}
    report = _agent()._normalize_report(raw, "Test Player", set())
    assert report["advanced"]["ts_pct"] == 0.558


def test_search_extracted_ts_pct_wins_over_derivation():
    raw = {
        "stats": {"pts": 13.1, "fga": 10.5, "fta": 2.8},
        "advanced": {"ts_pct": 0.584},
    }
    report = _agent()._normalize_report(raw, "Test Player", set())
    assert report["advanced"]["ts_pct"] == 0.584


def test_ts_pct_not_derived_without_attempts():
    raw = {"stats": {"pts": 13.1}}
    report = _agent()._normalize_report(raw, "Test Player", set())
    assert report["advanced"]["ts_pct"] is None


def test_sources_filtered_by_hostname():
    raw = {"sources": ["https://evil.com/?ref=espn.com", "https://www.espn.com/nba/x"]}
    found = {"https://evil.com/?ref=espn.com", "https://www.espn.com/nba/x", "https://duckduckgo.com/y"}
    report = _agent()._normalize_report(raw, "Test Player", found)
    assert report["sources"] == ["https://www.espn.com/nba/x"]


def test_a_page_that_no_tool_returned_is_not_a_source():
    raw = {"sources": ["https://en.wikipedia.org/wiki/Test_Player", "https://www.espn.com/nba/x"]}
    report = _agent()._normalize_report(raw, "Test Player", {"https://www.espn.com/nba/x"})
    assert report["sources"] == ["https://www.espn.com/nba/x"]


# Real search results from the run on 2026-12-25 12:55 UTC.
@pytest.mark.parametrize(
    ("player", "url", "about_them"),
    [
        ("Jordan Pope", "https://en.m.wikipedia.org/wiki/Jordan", False),
        ("Dylan Harper", "https://en.m.wikipedia.org/wiki/Bob_Dylan", False),
        ("Jalen Williams", "https://www.espn.com/nba/player/_/id/4437244/jalen-green", False),
        ("Cayden Boozer", "https://en.wikipedia.org/wiki/Gun_control", False),
        ("AJ Dybantsa", "https://www.espn.com/nba/player/stats/_/id/5142718/aj-dybantsa", True),
        ("Egor Dëmin", "https://www.espn.com/nba/player/_/id/5175643/egor-demin", True),
        ("Egor Demin", "https://en.wikipedia.org/wiki/Egor_D%C3%ABmin", True),
        ("", "https://en.wikipedia.org/wiki/Jordan", False),
    ],
)
def test_only_pages_about_the_player_count(player, url, about_them):
    assert names_player(player, url, None) is about_them


def test_a_title_can_name_the_player():
    assert names_player("VJ Edgecombe", "https://www.espn.com/nba/story/_/id/1", "V.J. Edgecombe scores 30")
