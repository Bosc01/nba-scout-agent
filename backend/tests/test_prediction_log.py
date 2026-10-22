"""Prediction log: one row per freshly generated report, none for cache hits,
source fetch times recorded honestly, and a failed write never loses the report."""

import json
import sqlite3
from datetime import UTC, datetime

import pytest

import agents.scout as scout_mod
from agents.scout import PROMPT_VERSION, ScoutAgent
from db.prediction_log import log_report
from tools import bbref

_REPORT = {
    "player_name": "Test Player",
    "team": "Duke",
    "season": "2025-26",
    "confidence": 0.62,
    "stats": {"pts": 14.0},
    "strengths": ["scores"],
    "draft_projection": {"year": 2026, "round": "Lottery", "notes": ""},
}


async def _none(*_args, **_kwargs):
    return None


@pytest.fixture
def log_path(tmp_path, monkeypatch):
    path = tmp_path / "predictions.db"
    monkeypatch.setenv("PREDICTION_LOG_PATH", str(path))
    monkeypatch.setattr(scout_mod, "get_cached_report", _none)
    monkeypatch.setattr(scout_mod, "set_cached_report", _none)
    monkeypatch.setattr(scout_mod.redis_cache, "get_json", _none)
    monkeypatch.setattr(scout_mod.redis_cache, "set_json", _none)
    scout_mod._report_cache.clear()
    yield path
    scout_mod._report_cache.clear()


def _rows(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute("SELECT * FROM predictions").fetchall()
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_fresh_report_logged_once_and_cache_hit_not_logged(log_path):
    agent = ScoutAgent()
    fetches = [{"tool": "get_college_stats", "status": "ok",
                "source_url": "https://www.sports-reference.com/cbb/players/x-1.html",
                "fetched_at": datetime.now(UTC).isoformat(), "season": "2025-26",
                "has_stats": True}]

    async def fake_generate_once(player_name, **_kwargs):
        agent.source_fetches = list(fetches)
        return dict(_REPORT)

    agent._generate_once = fake_generate_once

    await agent.generate_report("Test Player", team_context="Duke")
    await agent.generate_report("Test Player", team_context="Duke")  # in-memory cache hit

    rows = _rows(log_path)
    assert len(rows) == 1
    row = rows[0]
    assert row["searched_name"] == "Test Player"
    assert row["team_context"] == "Duke"
    assert row["team"] == "Duke"
    assert row["season"] == "2025-26"
    assert row["draft_year"] == 2026
    assert row["draft_round"] == "Lottery"
    assert row["confidence"] == 0.62
    assert row["model"] == ScoutAgent.MODEL
    assert row["prompt_version"] == PROMPT_VERSION
    assert json.loads(row["source_fetches_json"]) == fetches
    assert json.loads(row["validation_issues_json"]) == []
    assert json.loads(row["report_json"])["player_name"] == "Test Player"


@pytest.mark.asyncio
async def test_run_tool_records_fetch_times():
    agent = ScoutAgent()
    results = {
        "cached_page": {"status": "ok", "source_url": "u1", "fetched_at": "2026-10-21T04:00:00+00:00"},
        "old_cache_entry": {"status": "ok", "source_url": "u2", "fetched_at": None},
        "live_fetch": {"status": "blocked", "source_url": None},
        "crashed": {"error": "Tool execution failed: boom"},
        "search": [],
    }

    async def fake_inner(tool_name, tool_input):
        return results[tool_name]

    agent._run_tool_inner = fake_inner
    for name in results:
        await agent._run_tool(name, {})

    by_tool = {f["tool"]: f for f in agent.source_fetches}
    assert by_tool["cached_page"]["fetched_at"] == "2026-10-21T04:00:00+00:00"
    # Unknown age stays unknown instead of being stamped with the call time.
    assert by_tool["old_cache_entry"]["fetched_at"] is None
    assert by_tool["live_fetch"]["fetched_at"] is not None
    assert by_tool["live_fetch"]["status"] == "blocked"
    assert by_tool["crashed"]["status"] == "error"
    assert by_tool["search"]["status"] == "empty"


def test_failed_write_returns_none_instead_of_raising(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PREDICTION_LOG_PATH", str(tmp_path))  # a directory, not a file
    row_id = log_report(
        dict(_REPORT), searched_name="Test Player", team_context=None, model="m",
        prompt_version="p", source_fetches=[], validation_issues=[],
    )
    assert row_id is None
    assert "prediction log write failed" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_sr_get_cache_hit_returns_original_fetch_time(monkeypatch):
    async def cached_entry(_key):
        return {"status": 200, "text": "<html></html>", "final_url": "u",
                "fetched_at": "2026-10-21T04:00:00+00:00"}

    monkeypatch.setattr(bbref.redis_cache, "get_json", cached_entry)
    *_, fetched_at = await bbref._sr_get(None, "https://www.sports-reference.com/x")
    assert fetched_at == "2026-10-21T04:00:00+00:00"
