"""The Supabase client is optional, but the pinned packages must be able to build it."""

import asyncio
import threading
import time
from types import SimpleNamespace

import pytest

from db import cache, history


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setattr(cache, "_client", None)
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    # Shaped like a key, signed by nothing.
    monkeypatch.setenv("SUPABASE_ANON_KEY", "eyJhbGciOiJIUzI1NiJ9.eyJhIjoxfQ.abc")


def test_pinned_packages_can_build_the_client():
    assert cache.get_client() is not None


def test_new_style_secret_keys_are_accepted(monkeypatch):
    monkeypatch.setenv("SUPABASE_ANON_KEY", "sb_secret_notarealkey_abc123")
    assert cache.get_client() is not None


def test_saving_a_player_again_replaces_the_old_report():
    """The request itself is checked, because a fake table would accept anything."""
    sent = []

    class Table:
        def __init__(self, real):
            self.real = real

        def upsert(self, *args, **kwargs):
            query = self.real.upsert(*args, **kwargs)
            sent.append(query.request)
            return SimpleNamespace(execute=lambda: None)

    client = cache.get_client()
    cache._set_cached_report_sync(
        SimpleNamespace(table=lambda name: Table(client.table(name))), "a_player", {"team": "X"}
    )
    assert sent[0].params.get("on_conflict") == "player_key"
    assert "merge-duplicates" in sent[0].headers["prefer"]


@pytest.mark.asyncio
async def test_a_client_that_cannot_start_does_not_fail_the_request(monkeypatch):
    def broken(*_args):
        raise TypeError("unexpected keyword argument 'proxy'")

    monkeypatch.setattr(cache, "create_client", broken)
    assert await cache.get_cached_report("a player") is None


class Database:
    """A stand-in that fails when two threads use it at once, and on request."""

    def __init__(self, rows=(), failures=0, fail_on="select"):
        self.rows, self.failures, self.fail_on = list(rows), failures, fail_on
        self.busy, self.calls = threading.Lock(), []

    def table(self, _name):
        return Query(self)


class Query:
    def __init__(self, database):
        self.database, self.verb, self.key = database, None, None

    def __getattr__(self, name):
        def step(*args, **_):
            if name in ("select", "update", "insert", "upsert"):
                self.verb = name
            if name == "eq":
                self.key = args[1]
            return self

        return step

    def execute(self):
        db = self.database
        db.calls.append(self.verb)
        if not db.busy.acquire(blocking=False):
            raise RuntimeError("two threads on one connection")
        try:
            time.sleep(0.02)
            if self.verb == db.fail_on and db.failures:
                db.failures -= 1
                raise RuntimeError("the connection is gone")
            return SimpleNamespace(data=[r for r in db.rows if r["key"] == self.key])
        finally:
            db.busy.release()


ROWS = [{"key": k, "report": {"player_name": k}, "hit_count": 1} for k in ("one", "two")]


def use(monkeypatch, database):
    monkeypatch.setattr(cache, "create_client", lambda *_: database)
    return database


@pytest.mark.asyncio
async def test_compare_can_read_two_saved_reports_at_once(monkeypatch):
    use(monkeypatch, Database(ROWS))
    found = await asyncio.gather(cache.get_cached_report("one"), cache.get_cached_report("two"))
    assert [r["player_name"] for r in found] == ["one", "two"]


@pytest.mark.asyncio
async def test_a_failed_read_is_logged_and_tried_again(monkeypatch, caplog):
    use(monkeypatch, Database(ROWS, failures=1))
    assert await cache.get_cached_report("one") == {"player_name": "one"}
    assert "the connection is gone" in caplog.text


@pytest.mark.asyncio
async def test_a_failed_hit_count_does_not_lose_the_report(monkeypatch):
    use(monkeypatch, Database(ROWS, failures=9, fail_on="update"))
    assert await cache.get_cached_report("one") == {"player_name": "one"}


@pytest.mark.asyncio
async def test_a_new_player_is_not_an_error(monkeypatch, caplog):
    database = use(monkeypatch, Database(ROWS))
    assert await cache.get_cached_report("new") is None
    assert database.calls == ["select"] and caplog.text == ""


@pytest.mark.asyncio
async def test_a_search_is_never_recorded_twice(monkeypatch):
    database = use(monkeypatch, Database(failures=1, fail_on="insert"))
    await history.record_search("A Player", None, None, None, None)
    assert database.calls == ["insert"]


@pytest.mark.asyncio
async def test_a_database_that_stays_down_does_not_fail_the_request(monkeypatch):
    use(monkeypatch, Database(ROWS, failures=9))
    assert await cache.get_cached_report("one") is None
    assert (await cache.get_cache_stats())["cached_players"] == 0
