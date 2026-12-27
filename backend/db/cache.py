"""Persistent report cache backed by Supabase.

Every function degrades gracefully to a no-op when Supabase is not
configured (no SUPABASE_URL/KEY) or the client library is unavailable,
so the agent keeps working with only its in-memory cache.

The supabase-py client is synchronous, so every call runs in a worker
thread via asyncio.to_thread — otherwise a slow cache read would stall
the event loop and freeze in-flight SSE streams.
"""

import asyncio
import logging
import os
import threading

# Guard the import so a missing/broken `supabase` package can never crash the
# whole backend at import time — the cache simply disables itself.
try:
    from supabase import ClientOptions, create_client
except ImportError:  # pragma: no cover - package optional at runtime
    create_client = None

logger = logging.getLogger(__name__)

_client = None
_turn = threading.Lock()


def get_client():
    global _client
    if _client is None:
        if create_client is None:
            return None
        url = os.getenv("SUPABASE_URL")
        key = os.getenv("SUPABASE_ANON_KEY")
        if url and key:
            try:
                # Calls wait for each other, so a stuck one must give up soon.
                options = ClientOptions(postgrest_client_timeout=8)
                _client = create_client(url, key, options)
            except Exception as e:
                # The cache is optional, so a broken client must not fail a report.
                logger.warning("Supabase client could not start: %s", e)
    return _client


async def call(query, *args, retry: bool = True):
    """Run ``query(client, *args)`` in a worker thread. None when it cannot be done.

    One call at a time: Compare reads two reports at once, and two threads on one
    HTTP/2 connection can break each other's requests. A failure is logged, and
    tried once more on a new connection unless ``retry`` is off.
    """

    def take_turns():
        global _client
        with _turn:
            for attempts_left in (1, 0) if retry else (0,):
                client = get_client()
                if not client:
                    return None
                try:
                    return query(client, *args)
                except Exception as e:
                    _client = None
                    logger.warning(
                        "Supabase %s failed (%s: %s), retries left: %d",
                        query.__name__, type(e).__name__, e, attempts_left,
                    )
        return None

    return await asyncio.to_thread(take_turns)


def _get_cached_report_sync(client, player_key: str) -> dict | None:
    # Select hit_count too so we can increment it correctly on each hit.
    result = (
        client.table("report_cache")
        .select("report, hit_count")
        .eq("player_key", player_key)
        .limit(1)  # not single(), which raises when the player is new
        .execute()
    )
    if not result.data:
        return None
    row = result.data[0]
    try:
        client.table("report_cache").update({"hit_count": (row.get("hit_count") or 1) + 1}).eq(
            "player_key", player_key
        ).execute()
    except Exception as e:
        # The count is only a statistic. The report is what the visitor waits for.
        logger.warning("could not count a cache hit: %s", e)
    return row["report"]


async def get_cached_report(player_key: str) -> dict | None:
    return await call(_get_cached_report_sync, player_key)


def _set_cached_report_sync(client, player_key: str, report: dict) -> None:
    client.table("report_cache").upsert(
        {
            "player_key": player_key,
            "report": report,
            "hit_count": 1,
        },
        # Without this the conflict is checked on id, so a second report for the
        # same player breaks the unique key and the stale one stays.
        on_conflict="player_key",
    ).execute()


async def set_cached_report(player_key: str, report: dict) -> None:
    await call(_set_cached_report_sync, player_key, report)


def _get_cache_stats_sync(client) -> dict:
    result = client.table("report_cache").select("hit_count").execute()
    rows = result.data or []
    cached_players = len(rows)
    total_hits = sum(int(r.get("hit_count") or 0) for r in rows)
    # Each cached report cost one real API call to generate (hit_count starts
    # at 1); every hit beyond that first generation is a saved API call.
    api_calls_saved = max(0, total_hits - cached_players)
    return {
        "cached_players": cached_players,
        "total_hits": total_hits,
        "api_calls_saved": api_calls_saved,
    }


async def get_cache_stats() -> dict:
    """Aggregate usage metric: how many reports are cached and how many
    total API calls the cache has saved (hits beyond each report's first)."""
    stats = await call(_get_cache_stats_sync)
    return stats or {"cached_players": 0, "total_hits": 0, "api_calls_saved": 0}
