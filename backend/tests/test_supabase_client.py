"""The Supabase client is optional, but the pinned packages must be able to build it."""

from types import SimpleNamespace

import pytest

from db import cache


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
