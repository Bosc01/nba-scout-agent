"""Tests 1-5: table extraction against real saved HTML, the renamed-table
parse-failure signal, the _to_int regression, the ESPN table parser, and the
old-era namesake slug regression."""

import pytest
from bs4 import BeautifulSoup

from tools import bbref
from tools.bbref import _earlier_seasons, _extract_stats_from_table, _parse_espn_stats_tables, _to_int


def test_extract_stats_from_real_cbb_fixture(load_fixture):
    soup = BeautifulSoup(load_fixture("sr_cbb_jordan_pope.html"), "html.parser")
    stats, team, season = _extract_stats_from_table(soup, ["players_per_game"])
    assert stats is not None
    assert stats["pts"] == 13.1
    assert stats["reb"] == 2.1
    assert stats["ast"] == 1.9
    assert stats["fg_pct"] == 0.399
    assert stats["three_pct"] == 0.372
    assert stats["ft_pct"] == 0.840
    assert stats["fga"] == 10.5
    assert stats["fta"] == 2.8
    assert stats["games"] == 36
    assert stats["minutes"] == 29.1
    assert team == "Texas"
    assert season == "2025-26"


def test_extract_stats_from_comment_wrapped_table(load_fixture):
    soup = BeautifulSoup(load_fixture("sr_cbb_comment_wrapped.html"), "html.parser")
    stats, team, season = _extract_stats_from_table(soup, ["players_per_game"])
    assert stats is not None
    assert stats["pts"] == 13.1
    assert stats["games"] == 36
    assert season == "2025-26"


def test_renamed_table_is_a_distinguishable_parse_failure(load_fixture):
    """A renamed table id must NOT come back as all-None stats that read like
    'this player has no data'. It must be a parse failure the caller can
    surface as status=parse_failed."""
    soup = BeautifulSoup(load_fixture("sr_cbb_renamed_table.html"), "html.parser")
    stats, team, season = _extract_stats_from_table(soup, ["players_per_game"])
    assert stats is None
    assert team is None
    assert season is None


def test_to_int_regression():
    """_to_int's body was stranded as dead code after an unconditional return
    in another function, so games was silently null everywhere."""
    assert _to_int("82") == 82
    assert _to_int("82.0") == 82
    assert _to_int(None) is None
    assert _to_int("") is None
    assert _to_int("abc") is None


def test_espn_table_parser_alignment_and_pct_conversion(load_fixture):
    soup = BeautifulSoup(load_fixture("espn_stats_table.html"), "html.parser")
    stats = _parse_espn_stats_tables(soup)
    # The 2025-26 row is preferred; the mixed th+td header must be indexed as
    # one sequence so every value lands in the right column.
    assert stats["games"] == 36
    assert stats["minutes"] == 29.1
    assert stats["pts"] == 13.1
    assert stats["reb"] == 2.1
    assert stats["ast"] == 1.9
    # 46.8 → 0.468 conversion
    assert stats["fg_pct"] == 0.468
    assert stats["three_pct"] == 0.372
    assert stats["ft_pct"] == 0.84


@pytest.mark.asyncio
async def test_old_era_namesake_is_skipped_on_slug_and_in_search(load_fixture, monkeypatch):
    """cameron-boozer-1 is a 1994-95 Troy player with the same name as the
    2025-26 Duke freshman (cameron-boozer-3). Neither the slug fast path nor
    the search fallback may settle on the Troy page."""
    troy_html = load_fixture("sr_cbb_cameron_boozer_troy.html")
    search_html = load_fixture("sr_cbb_search_cameron_boozer.html")
    requested = []

    async def fake_sr_get(client, url):
        requested.append(url)
        if url.endswith("cameron-boozer-1.html"):
            return 200, troy_html, url, "2026-10-22T00:00:00+00:00"
        if "search.fcgi" in url:
            return 200, search_html, url, "2026-10-22T00:00:00+00:00"
        return 404, "", url, "2026-10-22T00:00:00+00:00"

    monkeypatch.setattr(bbref, "_sr_get", fake_sr_get)
    result = await bbref.get_college_stats("Cameron Boozer")

    assert requested[-1] == "https://www.sports-reference.com/cbb/players/cameron-boozer-3.html"
    assert result["status"] != "ok"
    assert result["team"] != "Troy"


def _season(season, team, games, points):
    cells = {"team_name_abbr": team, "games": games, "pts_per_g": points, "trb_per_g": 5.3, "ast_per_g": 3.4}
    return f'<tr><th data-stat="year_id">{season}</th>' + "".join(
        f'<td data-stat="{name}">{value}</td>' for name, value in cells.items()
    ) + "</tr>"


def _table(*rows):
    return BeautifulSoup(f'<table id="per_game_stats"><tbody>{"".join(rows)}</tbody></table>', "html.parser")


def test_earlier_seasons_tell_an_injured_player_from_an_unproven_one():
    # Kon Knueppel on 2026-12-25: one game this season, 81 the season before.
    soup = _table(_season("2025-26", "CHO", 81, 18.5), _season("2026-27", "CHO", 1, 3.0))
    assert _extract_stats_from_table(soup, ["per_game_stats"])[0]["games"] == 1
    assert _earlier_seasons(soup, ["per_game_stats"], "2026-27") == [
        {"season": "2025-26", "team": "CHO", "games": 81, "pts": 18.5, "reb": 5.3, "ast": 3.4}
    ]


def test_a_traded_player_has_one_row_for_an_earlier_season():
    soup = _table(
        _season("2025-26", "2TM", 60, 10.0), _season("2025-26", "MIA", 40, 9.0),
        _season("2025-26", "MIL", 20, 12.0), _season("2026-27", "MIL", 21, 7.9),
    )
    assert [(s["team"], s["games"]) for s in _earlier_seasons(soup, ["per_game_stats"], "2026-27")] == [("2TM", 60)]


def test_a_first_season_has_nothing_before_it():
    soup = _table(_season("2026-27", "WAS", 27, 17.1))
    assert _earlier_seasons(soup, ["per_game_stats"], "2026-27") == []
    assert _earlier_seasons(BeautifulSoup("", "html.parser"), ["per_game_stats"], None) == []


def test_birth_date_from_the_real_nba_page(load_fixture):
    page = BeautifulSoup(load_fixture("bbref_per_game_cooper_flagg.html"), "html.parser")
    assert bbref._birth_date(page) == "2006-12-21"
    college = BeautifulSoup(load_fixture("sr_cbb_jordan_pope.html"), "html.parser")
    assert bbref._birth_date(college) is None


def test_advanced_stats_from_the_nba_table(load_fixture):
    page = BeautifulSoup(load_fixture("bbref_advanced_cooper_flagg.html"), "html.parser")
    assert bbref._advanced_stats(page, "advanced", "2026-27") == {
        "ts_pct": 0.612, "usg_pct": 0.31, "bpm": 8.5, "per": 26.9,
    }
    # A season that the table does not have must not borrow another one.
    assert bbref._advanced_stats(page, "advanced", "2024-25") is None
    assert bbref._advanced_stats(page, "advanced", None) is None


def test_advanced_stats_from_the_commented_college_table(load_fixture):
    page = BeautifulSoup(load_fixture("sr_cbb_advanced_jordan_pope.html"), "html.parser")
    assert bbref._advanced_stats(page, "players_advanced", "2025-26") == {
        "ts_pct": 0.555, "usg_pct": 0.217, "bpm": 3.5, "per": 14.7,
    }
    other = BeautifulSoup(load_fixture("sr_cbb_jordan_pope.html"), "html.parser")
    assert bbref._advanced_stats(other, "players_advanced", "2025-26") is None


def test_no_advanced_stats_after_one_minute(load_fixture):
    """Kam Jones on 2026-12-26: one minute, PER 100.1, and BPM 54.5."""
    html = load_fixture("bbref_advanced_cooper_flagg.html").replace(">985<", ">1<")
    page = BeautifulSoup(html, "html.parser")
    assert bbref._advanced_stats(page, "advanced", "2026-27") is None
    assert bbref._advanced_stats(page, "advanced", "2025-26") is not None
