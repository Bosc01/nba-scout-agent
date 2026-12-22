"""The Supabase client is optional, but the pinned packages must be able to build it."""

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


@pytest.mark.asyncio
async def test_a_client_that_cannot_start_does_not_fail_the_request(monkeypatch):
    def broken(*_args):
        raise TypeError("unexpected keyword argument 'proxy'")

    monkeypatch.setattr(cache, "create_client", broken)
    assert await cache.get_cached_report("a player") is None
