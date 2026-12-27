"""Test 8: _generate_once against a stubbed Anthropic client.

Seven tool_use blocks arrive at once: exactly five (MAX_TOOL_CALLS) run, the
extras receive budget-exhausted tool_results, one final forced no-tools call
produces the JSON, and a run that never returns text raises EmptyReportError
instead of producing a cacheable all-null report.
"""

import json
from datetime import UTC, datetime

import pytest

import agents.scout as scout_mod
from agents.scout import EmptyReportError, ScoutAgent, age_today, is_another_player, known_wingspan


class _Block:
    def __init__(self, block_type: str, **attrs):
        self.type = block_type
        for key, value in attrs.items():
            setattr(self, key, value)


def _tool_use(i: int) -> _Block:
    return _Block("tool_use", id=f"tu_{i}", name="web_search", input={"query": f"query {i}"})


def _text(text: str) -> _Block:
    return _Block("text", text=text)


class _Response:
    def __init__(self, content):
        self.content = content


_VALID_REPORT = {
    "player_name": "Test Player",
    "confidence": 0.9,
    "stats": {"pts": 10.0},
    "strengths": ["scores"],
    "sources": [],
}


def _stubbed_agent(responses: list[_Response]) -> tuple[ScoutAgent, list, list]:
    agent = ScoutAgent()
    create_calls: list[dict] = []
    executed_tools: list[str] = []

    async def fake_create(**kwargs):
        create_calls.append(kwargs)
        return responses[len(create_calls) - 1]

    async def fake_run_tool_inner(tool_name: str, tool_input: dict):
        executed_tools.append(tool_name)
        agent.tool_call_counts["web_search"] += 1
        return [{"title": "t", "url": "https://www.espn.com/x", "snippet": "s"}]

    agent.client.messages.create = fake_create
    agent._run_tool_inner = fake_run_tool_inner
    return agent, create_calls, executed_tools


@pytest.mark.asyncio
async def test_budget_enforced_and_final_forced_call():
    agent, create_calls, executed_tools = _stubbed_agent(
        [
            _Response([_tool_use(i) for i in range(7)]),
            _Response([_text(json.dumps(_VALID_REPORT))]),
        ]
    )

    report = await agent._generate_once("Test Player")

    # Exactly MAX_TOOL_CALLS tools ran, and only two API calls happened.
    assert len(executed_tools) == ScoutAgent.MAX_TOOL_CALLS == 5
    assert len(create_calls) == 2

    # The final call forces JSON: no more tools allowed.
    assert create_calls[1]["tool_choice"] == {"type": "none"}

    # All 7 tool_use blocks got a tool_result; the 2 extras carry the
    # budget-exhausted error, and the nudge rides in the same user message.
    final_user_message = create_calls[1]["messages"][-1]
    assert final_user_message["role"] == "user"
    blocks = final_user_message["content"]
    tool_results = [b for b in blocks if b.get("type") == "tool_result"]
    text_blocks = [b for b in blocks if b.get("type") == "text"]
    assert len(tool_results) == 7
    exhausted = [b for b in tool_results if "budget exhausted" in b["content"].lower()]
    assert len(exhausted) == 2
    assert len(text_blocks) == 1
    assert "budget exhausted" in text_blocks[0]["text"].lower()

    # Executed tool results are wrapped as untrusted retrieved content.
    wrapped = [b for b in tool_results if "UNTRUSTED RETRIEVED CONTENT" in b["content"]]
    assert len(wrapped) == 5

    assert report["player_name"] == "Test Player"
    # No scraper returned stats, so confidence is capped at 0.5.
    assert report["confidence"] == 0.5


@pytest.mark.asyncio
async def test_no_text_output_raises_instead_of_null_report():
    agent, _, _ = _stubbed_agent(
        [
            _Response([_tool_use(i) for i in range(7)]),
            _Response([]),  # model never emits a text block
        ]
    )
    with pytest.raises(EmptyReportError):
        await agent._generate_once("Test Player")


@pytest.mark.asyncio
async def test_unparseable_output_raises_instead_of_null_report():
    agent, _, _ = _stubbed_agent(
        [
            _Response([_tool_use(i) for i in range(7)]),
            _Response([_text("Sorry, I could not produce the repo")]),  # truncated prose
        ]
    )
    with pytest.raises(EmptyReportError):
        await agent._generate_once("Test Player")


@pytest.mark.asyncio
@pytest.mark.parametrize(("tool", "projected"), [("get_player_stats", False), ("get_college_stats", True)])
async def test_a_player_already_in_the_nba_gets_no_draft_projection(tool, projected):
    call = _Block("tool_use", id="tu_0", name=tool, input={"player_name": "Test Player"})
    report = _VALID_REPORT | {"draft_projection": {"year": 2025, "round": "Late First", "notes": ""}}
    agent, _, _ = _stubbed_agent([_Response([call]), _Response([_text(json.dumps(report))])])

    async def one_stats_page(tool_name: str, tool_input: dict):
        return {"status": "ok", "pts": 10.0, "team": "Utah Jazz", "season": "2026-27", "confidence": 1.0}

    agent._run_tool_inner = one_stats_page
    assert bool((await agent._generate_once("Test Player"))["draft_projection"]) is projected


@pytest.mark.asyncio
async def test_thinking_goes_back_to_the_model_unchanged():
    thinking = _Block("thinking", thinking="", signature="abc")
    hidden = _Block("redacted_thinking", data="xyz")
    agent, create_calls, _ = _stubbed_agent(
        [
            _Response([thinking, hidden, _tool_use(0)]),
            _Response([thinking, _text(json.dumps(_VALID_REPORT))]),
        ]
    )
    report = await agent._generate_once("Test Player")

    sent_back = create_calls[1]["messages"][1]["content"]
    assert sent_back[0] == {"type": "thinking", "thinking": "", "signature": "abc"}
    assert sent_back[1] == {"type": "redacted_thinking", "data": "xyz"}
    assert sent_back[2]["type"] == "tool_use"
    assert report["player_name"] == "Test Player"


@pytest.mark.asyncio
async def test_no_setting_that_this_model_rejects():
    agent, create_calls, _ = _stubbed_agent([_Response([_text(json.dumps(_VALID_REPORT))])])
    await agent._generate_once("Test Player")
    assert not {"temperature", "top_p", "top_k"} & set(create_calls[0])
    assert create_calls[0]["thinking"] == {"type": "between_tools"}


@pytest.mark.parametrize(
    ("born", "age"), [("2006-12-21", 20), ("2006-12-26", 20), ("2006-12-27", 19), (None, None)]
)
def test_age_comes_from_the_birth_date(born, age):
    fetches = [{"tool": "web_search"}, {"tool": "get_player_stats", "birth_date": born}]
    assert age_today(fetches, datetime(2026, 12, 26, tzinfo=UTC)) == age


@pytest.mark.asyncio
async def test_a_guessed_age_never_reaches_the_report():
    guess = json.dumps(_VALID_REPORT | {"age": 33})
    agent, _, _ = _stubbed_agent([_Response([_tool_use(0)]), _Response([_text(guess)])])
    assert (await agent._generate_once("Test Player"))["age"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("season", "usage"), [("2026-27", 0.31), ("2025-26", 0.5)])
async def test_advanced_stats_come_from_the_page_for_the_same_season(season, usage):
    page = {"ts_pct": 0.612, "usg_pct": 0.31, "bpm": 8.5, "per": 26.9}
    call = _Block("tool_use", id="tu_0", name="get_player_stats", input={"player_name": "Test Player"})
    report = json.dumps(_VALID_REPORT | {"season": season, "advanced": {"usg_pct": 0.5}})
    agent, _, _ = _stubbed_agent([_Response([call]), _Response([_text(report)])])

    async def one_stats_page(tool_name: str, tool_input: dict):
        return {"status": "ok", "pts": 10.0, "season": "2026-27", "confidence": 1.0, "advanced": page}

    agent._run_tool_inner = one_stats_page
    assert (await agent._generate_once("Test Player"))["advanced"]["usg_pct"] == usage


@pytest.mark.asyncio
@pytest.mark.parametrize(("games", "true_shooting"), [(1, None), (30, 0.5)])
async def test_true_shooting_is_hidden_after_a_few_minutes(games, true_shooting):
    stats = {"pts": 10.0, "fga": 10.0, "fta": 0.0, "games": games, "minutes": 20.0}
    report = json.dumps(_VALID_REPORT | {"stats": stats})
    agent, _, _ = _stubbed_agent([_Response([_tool_use(0)]), _Response([_text(report)])])
    assert (await agent._generate_once("Test Player"))["advanced"]["ts_pct"] == true_shooting


@pytest.mark.parametrize(
    ("college_season", "another"),
    [("2026-27", True), ("2025-26", True), ("2024-25", False), ("2027-28", False), (None, False)],
)
def test_a_college_season_during_an_nba_career_is_another_player(college_season, another):
    nba = {"status": "ok", "season": "2026-27", "earlier_seasons": [{"season": "2025-26"}]}
    assert is_another_player(nba, {"status": "ok", "season": college_season}) is another
    assert is_another_player({"status": "not_found"}, {"status": "ok", "season": college_season}) is False


@pytest.mark.asyncio
async def test_nothing_from_a_namesake_reaches_the_model_or_the_report():
    """Kam Jones of the Bucks and Kamari Jones of LIU, as found on 2026-12-26."""
    names = ("get_player_stats", "get_college_stats")
    calls = [_Block("tool_use", id=n, name=n, input={"player_name": "Kam Jones"}) for n in names]
    site = "https://www.sports-reference.com/cbb/players/kamari-jones-1.html"
    report = json.dumps(_VALID_REPORT | {"season": "2026-27", "sources": [site]})
    agent, create_calls, _ = _stubbed_agent([_Response(calls), _Response([_text(report)])])

    async def two_pages(tool_name: str, tool_input: dict):
        if tool_name == "get_player_stats":
            return {"status": "ok", "season": "2026-27", "team": "Milwaukee Bucks", "pts": 2.0,
                    "confidence": 0.6, "advanced": None, "earlier_seasons": []}
        return {"status": "ok", "season": "2026-27", "team": "LIU", "pts": 9.0, "confidence": 1.0,
                "source_url": site, "advanced": {"ts_pct": 0.497, "per": 9.5}}

    agent._run_tool_inner = two_pages
    result = await agent._generate_once("Kam Jones")
    assert "LIU" not in json.dumps(create_calls[1]["messages"])
    assert result["advanced"]["per"] is None
    assert result["sources"] == []
    assert result["team"] == "Milwaukee Bucks"
    assert result["confidence"] == 0.6


@pytest.mark.asyncio
async def test_the_model_gets_the_age_and_not_the_birth_date():
    call = _Block("tool_use", id="tu_0", name="get_player_stats", input={"player_name": "Test Player"})
    agent, create_calls, _ = _stubbed_agent([_Response([call]), _Response([_text(json.dumps(_VALID_REPORT))])])

    async def one_stats_page(tool_name: str, tool_input: dict):
        return {"status": "ok", "pts": 10.0, "season": "2026-27", "confidence": 1.0, "birth_date": "2006-12-21"}

    agent._run_tool_inner = one_stats_page
    report = await agent._generate_once("Test Player")
    seen_by_model = json.dumps(create_calls[1]["messages"]).replace("\\", "")
    assert "2006-12-21" not in seen_by_model
    assert f'"age": {report["age"]}' in seen_by_model


@pytest.mark.asyncio
async def test_a_player_is_never_compared_to_himself():
    comp = {"name": "Test Player", "reasoning": "No true comparison exists."}
    report = json.dumps(_VALID_REPORT | {"nba_comp": comp})
    agent, _, _ = _stubbed_agent([_Response([_tool_use(0)]), _Response([_text(report)])])
    result = await agent._generate_once("Test Player")
    assert result["nba_comp"] == {"name": None, "reasoning": "No true comparison exists."}


SAVED = {
    "player_name": "Test Player",
    "physical": {"wingspan": "7-0", "wingspan_source": "https://www.nba.com/x"},
}


def test_only_a_wingspan_with_a_source_is_kept():
    assert known_wingspan("Test Player", SAVED)["wingspan"] == "7-0"
    assert known_wingspan("Other Player", SAVED) is None
    assert known_wingspan("Test Player", SAVED | {"physical": {"wingspan": "7-0"}}) is None
    assert known_wingspan("Test Player", {"player_name": "Test Player", "physical": None}) is None
    assert known_wingspan("Test Player", None) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("saved_before", [True, False])
async def test_a_known_wingspan_is_not_searched_for_again(monkeypatch, saved_before):
    searches = []

    async def no_answer(player_name, team=""):
        searches.append(player_name)
        return {"status": "not_found", "wingspan": None, "source_url": None}

    async def saved_report(player_key):
        return SAVED if saved_before else None  # no data_fetched_at, so it is too old to show

    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(scout_mod, "get_wingspan", no_answer)
    monkeypatch.setattr(scout_mod, "get_cached_report", saved_report)
    monkeypatch.setattr(scout_mod, "set_cached_report", nothing)
    monkeypatch.setattr(scout_mod.redis_cache, "get_json", nothing)
    monkeypatch.setattr(scout_mod.redis_cache, "set_json", nothing)
    monkeypatch.setattr(scout_mod, "check_freshness", lambda *a: ([], "2026-12-26T00:00:00+00:00"))
    monkeypatch.setattr(scout_mod, "log_report", lambda *a, **k: None)
    monkeypatch.setattr(scout_mod, "_report_cache", {})

    call = _Block("tool_use", id="w", name="get_wingspan", input={"player_name": "Test Player"})
    agent, create_calls, _ = _stubbed_agent([_Response([call]), _Response([_text(json.dumps(_VALID_REPORT))])])
    del agent._run_tool_inner  # the real tool code
    monkeypatch.setattr(agent, "_validate_report", lambda *a: [])
    report = await agent.generate_report("Test Player")

    if saved_before:
        assert searches == []
        assert report["physical"]["wingspan"] == "7-0"
        assert report["physical"]["wingspan_source"] in report["sources"]
        assert "7-0" in json.dumps(create_calls[1]["messages"])
    else:
        assert searches == ["Test Player"]
        assert report["physical"]["wingspan"] is None


@pytest.mark.asyncio
async def test_a_misspelled_name_is_not_paid_for_twice(monkeypatch):
    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(scout_mod, "get_cached_report", nothing)
    monkeypatch.setattr(scout_mod, "set_cached_report", nothing)
    monkeypatch.setattr(scout_mod.redis_cache, "get_json", nothing)
    monkeypatch.setattr(scout_mod.redis_cache, "set_json", nothing)
    monkeypatch.setattr(scout_mod, "check_freshness", lambda *a: ([], datetime.now(UTC).isoformat()))
    monkeypatch.setattr(scout_mod, "log_report", lambda *a, **k: None)
    monkeypatch.setattr(scout_mod, "_report_cache", {})

    agent, create_calls, _ = _stubbed_agent([_Response([_text(json.dumps(_VALID_REPORT))])])
    monkeypatch.setattr(agent, "_validate_report", lambda *a: [])
    await agent.generate_report("tst player")
    again = await agent.generate_report("Test Player")

    assert again["cached"] is True
    assert len(create_calls) == 1
