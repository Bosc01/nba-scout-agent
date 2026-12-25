"""Fail closed: the agent refuses to report on stale or missing stats data,
says why, logs and caches nothing, and never serves a stale cached report."""

import asyncio
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import agents.scout as scout_mod
import main
from agents.scout import DataRefusal, ScoutAgent, check_freshness

NOW = datetime(2026, 10, 22, 18, 0, tzinfo=UTC)


def _fetch(tool="get_college_stats", *, hours_old=1.0, season="2025-26", has_stats=True,
           status="ok", fetched_at="computed"):
    if fetched_at == "computed":
        fetched_at = (NOW - timedelta(hours=hours_old)).isoformat()
    return {"tool": tool, "status": status, "source_url": "u", "fetched_at": fetched_at,
            "season": season, "has_stats": has_stats}


# --- the check itself -------------------------------------------------------

def test_fresh_data_passes_and_reports_its_fetch_time():
    fetch = _fetch(hours_old=2)
    reasons, fetched_at = check_freshness([fetch], "2025-26", NOW, 24)
    assert reasons == []
    assert fetched_at == fetch["fetched_at"]


def test_stale_data_refused():
    reasons, fetched_at = check_freshness([_fetch(hours_old=30)], "2025-26", NOW, 24)
    assert reasons == ["get_college_stats data is 30.0 hours old (limit 24)"]
    assert fetched_at is None


def test_limit_is_configurable():
    fetch = _fetch(hours_old=1)  # fresh at 24 hours, stale at 45 minutes
    assert check_freshness([fetch], None, NOW, 24)[0] == []
    assert check_freshness([fetch], None, NOW, 0.75)[0] == [
        "get_college_stats data is 1.0 hours old (limit 0.75)"
    ]


def test_missing_fetch_time_refused():
    reasons, _ = check_freshness([_fetch(fetched_at=None)], "2025-26", NOW, 24)
    assert reasons == ["get_college_stats data has no known fetch time"]


def test_missing_stats_refused_with_what_was_tried():
    fetches = [
        _fetch("get_player_stats", status="not_found", has_stats=False),
        _fetch("get_college_stats", status="blocked", has_stats=False),
        _fetch("web_search", has_stats=False),
    ]
    reasons, _ = check_freshness(fetches, None, NOW, 24)
    assert reasons == [
        "no stats source returned data (tried: get_player_stats not_found, get_college_stats blocked)"
    ]


def test_stale_season_refused():
    # The real Sports Reference bug: a different Cameron Boozer, Troy 1994-95.
    reasons, _ = check_freshness([_fetch(season="1994-95")], "2025-26", NOW, 24)
    assert reasons == ["get_college_stats data is from the 1994-95 season"]


def test_report_season_stale_even_when_a_source_is_fresh():
    reasons, _ = check_freshness([_fetch()], "1994-95", NOW, 24)
    assert reasons == ["report describes the 1994-95 season"]


def test_one_fresh_source_is_enough_and_unknown_season_is_not_stale():
    stale = _fetch("get_college_stats", hours_old=40)
    fresh = _fetch("get_euroleague_stats", hours_old=1, season=None)
    reasons, fetched_at = check_freshness([stale, fresh], None, NOW, 24)
    assert reasons == []
    assert fetched_at == fresh["fetched_at"]


# --- the agent --------------------------------------------------------------

@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """No real caches, a throwaway prediction log, and a record of cache writes."""
    writes = []

    async def none(*_args, **_kwargs):
        return None

    async def record_write(key, report, *_args):
        writes.append(key)

    monkeypatch.setenv("PREDICTION_LOG_PATH", str(tmp_path / "predictions.db"))
    monkeypatch.setattr(scout_mod, "get_cached_report", none)
    monkeypatch.setattr(scout_mod, "set_cached_report", none)
    monkeypatch.setattr(scout_mod.redis_cache, "get_json", none)
    monkeypatch.setattr(scout_mod.redis_cache, "set_json", record_write)
    scout_mod._report_cache.clear()
    yield tmp_path / "predictions.db", writes
    scout_mod._report_cache.clear()


def _agent_with(fetches, season="2025-26"):
    agent = ScoutAgent()

    async def fake_generate_once(player_name, **_kwargs):
        agent.source_fetches = fetches
        return {"player_name": player_name, "team": "Duke", "season": season,
                "confidence": 0.6, "stats": {"pts": 14.0}, "strengths": ["scores"]}

    agent._generate_once = fake_generate_once
    return agent


def _logged_rows(path):
    if not path.exists():
        return 0
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT COUNT(*) FROM predictions").fetchone()[0]
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_refusal_says_why_and_logs_and_caches_nothing(isolated):
    log_path, writes = isolated
    stale = {"tool": "get_college_stats", "status": "ok", "source_url": "u",
             "fetched_at": "2026-01-01T00:00:00+00:00", "season": "2025-26", "has_stats": True}
    agent = _agent_with([stale])

    with pytest.raises(DataRefusal) as exc:
        await agent.generate_report("Cameron Boozer")

    assert str(exc.value).startswith("No report for Cameron Boozer: not enough fresh data")
    assert "hours old (limit 24)" in str(exc.value)
    assert _logged_rows(log_path) == 0
    assert writes == []
    assert "cameron boozer" not in scout_mod._report_cache


@pytest.mark.asyncio
async def test_fresh_report_carries_its_data_age(isolated):
    log_path, writes = isolated
    fresh = {"tool": "get_college_stats", "status": "ok", "source_url": "u",
             "fetched_at": datetime.now(UTC).isoformat(), "season": "2025-26", "has_stats": True}
    report = await _agent_with([fresh]).generate_report("Cameron Boozer")

    assert report["data_fetched_at"] == fresh["fetched_at"]
    assert _logged_rows(log_path) == 1
    assert writes == ["scout:cameron boozer"]


@pytest.mark.asyncio
async def test_stale_cached_report_is_regenerated_not_served(isolated, monkeypatch):
    old = (datetime.now(UTC) - timedelta(hours=30)).isoformat()

    async def stale_hit(_key):
        return {"player_name": "Cameron Boozer", "data_fetched_at": old, "season": "2025-26"}

    monkeypatch.setattr(scout_mod.redis_cache, "get_json", stale_hit)
    fresh = {"tool": "get_college_stats", "status": "ok", "source_url": "u",
             "fetched_at": datetime.now(UTC).isoformat(), "season": "2025-26", "has_stats": True}
    report = await _agent_with([fresh]).generate_report("Cameron Boozer")

    assert "cached" not in report
    assert report["data_fetched_at"] == fresh["fetched_at"]


@pytest.mark.asyncio
async def test_cached_report_without_data_age_counts_as_stale(isolated, monkeypatch):
    async def legacy_hit(_key):
        return {"player_name": "Cameron Boozer", "season": "2025-26"}

    monkeypatch.setattr(scout_mod.redis_cache, "get_json", legacy_hit)
    agent = _agent_with([])  # regeneration finds no stats, so it refuses
    with pytest.raises(DataRefusal, match="no stats source returned data"):
        await agent.generate_report("Cameron Boozer")


# --- the API ----------------------------------------------------------------

def test_compare_returns_422_with_reason_and_counts_a_refusal(monkeypatch):
    async def not_limited(_ip):
        return False

    async def refuse(self, player_name, **_kwargs):
        raise DataRefusal(player_name, ["get_college_stats data has no known fetch time"])

    monkeypatch.setattr(main, "_is_rate_limited", not_limited)
    monkeypatch.setattr(ScoutAgent, "generate_report", refuse)
    before = dict(main.request_metrics)

    response = TestClient(main.app).post(
        "/compare", json={"player_one": "Cameron Boozer", "player_two": "AJ Dybantsa"}
    )

    assert response.status_code == 422
    assert "no known fetch time" in response.json()["detail"]
    assert main.request_metrics["refused"] == before["refused"] + 1
    assert main.request_metrics["failed"] == before["failed"]


def test_a_provider_error_never_reaches_the_visitor(monkeypatch):
    async def not_limited(_ip):
        return False

    async def crash(self, player_name, **_kwargs):
        raise RuntimeError("Error code: 400 - request_id req_123")

    monkeypatch.setattr(main, "_is_rate_limited", not_limited)
    monkeypatch.setattr(ScoutAgent, "generate_report", crash)
    client = TestClient(main.app)

    compared = client.post(
        "/compare", json={"player_one": "Cameron Boozer", "player_two": "AJ Dybantsa"}
    )
    streamed = client.post("/scout/stream", json={"player_name": "Cameron Boozer"})
    asyncio.run(main._run_scout_job("job-1", "Cameron Boozer", "1.2.3.4"))

    assert compared.status_code == 500
    for text in (compared.text, streamed.text, main.jobs["job-1"]["detail"]):
        assert "req_123" not in text
        assert main.FAILED in text
