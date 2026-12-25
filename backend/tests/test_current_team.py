"""A report names the team that the player is on now."""

import json
from datetime import UTC, datetime

import pytest
from bs4 import BeautifulSoup

from agents.scout import ScoutAgent, season_label, team_this_season
from tests.test_generate_once import _Response, _stubbed_agent, _text, _tool_use
from tools import bbref

DECEMBER = datetime(2026, 12, 24, tzinfo=UTC)


@pytest.mark.parametrize(
    ("month", "expected"), [(1, "2025-26"), (6, "2025-26"), (7, "2026-27"), (12, "2026-27")]
)
def test_season_label(month, expected):
    assert season_label(datetime(2026, month, 1, tzinfo=UTC)) == expected


def test_the_century_rolls_over():
    assert season_label(datetime(2099, 12, 1, tzinfo=UTC)) == "2099-00"


def test_the_prompt_asks_about_the_season_under_way():
    prompt = ScoutAgent._system_prompt(DECEMBER)
    assert "<SEASON>" not in prompt
    assert "current team 2026-27" in prompt
    assert "2025-26" not in prompt


def _page(tool, team, season, has_stats=True):
    return {"tool": tool, "team": team, "season": season, "has_stats": has_stats}


@pytest.mark.parametrize(
    ("fetches", "expected"),
    [
        ([_page("get_college_stats", "Kansas", "2025-26"), _page("get_player_stats", "Utah Jazz", "2026-27")], "Utah Jazz"),
        ([_page("get_college_stats", "Gonzaga", "2026-27")], "Gonzaga"),
        # A namesake in college this season does not replace the NBA player.
        ([_page("get_college_stats", "Troy", "2026-27"), _page("get_player_stats", "Bucks", "2026-27")], "Bucks"),
        ([_page("get_college_stats", "Texas", "2025-26")], None),
        ([_page("get_college_stats", None, "2026-27")], None),
        ([_page("get_college_stats", "Duke", "2026-27", has_stats=False)], None),
        ([_page("get_player_stats", "2TM", "2026-27")], None),
        ([_page("get_player_stats", "MIL", "2026-27")], None),
        ([_page("get_college_stats", "BYU", "2026-27")], "BYU"),
        ([], None),
    ],
)
def test_team_this_season(fetches, expected):
    assert team_this_season(fetches, DECEMBER) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reported", "context", "expected"),
    [
        ("Kansas", None, "Utah Jazz"),
        (None, None, "Utah Jazz"),
        ("Utah Jazz (NBA)", None, "Utah Jazz (NBA)"),
        ("Kansas", "Kansas", "Kansas"),
    ],
)
async def test_the_stats_page_settles_the_team(reported, context, expected):
    report = {"player_name": "Test Player", "team": reported, "confidence": 0.9, "stats": {"pts": 1.0}}
    agent, _, _ = _stubbed_agent(
        [_Response([_tool_use(i) for i in range(5)]), _Response([_text(json.dumps(report))])]
    )
    run_tool = agent._run_tool_inner

    async def with_stats_page(tool_name, tool_input):
        await run_tool(tool_name, tool_input)
        return {"status": "ok", "team": "Utah Jazz", "season": season_label(datetime.now(UTC)), "pts": 1.0}

    agent._run_tool_inner = with_stats_page
    # The stubbed calls are named web_search; give the page the name of a stats tool.
    original = agent._run_tool

    async def as_stats_tool(tool_name, tool_input):
        return await original(tool_name="get_player_stats", tool_input=tool_input)

    agent._run_tool = as_stats_tool
    result = await agent._generate_once("Test Player", team_context=context)
    assert result["team"] == expected


@pytest.mark.asyncio
async def test_the_high_school_is_not_the_college_team(load_fixture, monkeypatch):
    html = load_fixture("sr_cbb_jordan_pope.html")
    assert "High School:" in html

    async def fake_sr_get(client, url):
        if url.endswith("jordan-pope-1.html"):
            return 200, html, url, "2026-10-22T00:00:00+00:00"
        return 404, "", url, "2026-10-22T00:00:00+00:00"

    monkeypatch.setattr(bbref, "_sr_get", fake_sr_get)
    result = await bbref.get_college_stats("Jordan Pope")
    assert result["status"] == "ok"
    assert result["team"] == "Texas"


@pytest.mark.asyncio
async def test_the_newest_season_beats_the_bio(load_fixture, monkeypatch):
    """After a transfer, the bio can still open with the first school."""
    html = load_fixture("sr_cbb_jordan_pope.html").replace("Schools:", "School:")

    async def fake_sr_get(client, url):
        if url.endswith("jordan-pope-1.html"):
            return 200, html, url, "2026-10-22T00:00:00+00:00"
        return 404, "", url, "2026-10-22T00:00:00+00:00"

    monkeypatch.setattr(bbref, "_sr_get", fake_sr_get)
    assert (await bbref.get_college_stats("Jordan Pope"))["team"] == "Texas"


def test_a_single_school_line_is_still_read():
    meta = "<div id='meta'><p>High School: Freedom (CA)</p><p>School: Gonzaga (Men)</p></div>"
    soup = BeautifulSoup(meta, "html.parser")
    assert bbref._parse_meta_bio(soup, team_label="School")[3] == "Gonzaga"


@pytest.mark.parametrize(
    ("typed", "page"),
    [("Egor Demin", "Egor Dëmin"), ("Kasparas Jakucionis", "Kasparas Jakučionis"), ("Luka Doncic", "Luka Dončić")],
)
def test_accents_do_not_hide_a_player(typed, page):
    assert bbref._is_same_player(typed, page)
    assert bbref._is_same_player(page, typed)


def test_accents_do_not_join_two_players():
    assert not bbref._is_same_player("Jalen Williams", "Jaylen Williams")


def test_espn_takes_the_newest_season():
    head = "".join(f"<td>{h}</td>" for h in ("SEASON", "GP", "FG%", "3P%", "FT%", "REB", "AST", "PTS"))
    rows = "".join(
        f"<tr><td>{season}</td><td>30</td><td>45</td><td>35</td><td>80</td><td>5</td><td>3</td><td>{pts}</td></tr>"
        for season, pts in (("2024-25", 8), ("2025-26", 12), ("2026-27", 18), ("Career", 13))
    )
    soup = BeautifulSoup(f"<table><tr>{head}</tr>{rows}</table>", "html.parser")
    assert bbref._parse_espn_stats_tables(soup)["pts"] == 18
