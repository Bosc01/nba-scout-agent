from __future__ import annotations

import asyncio
import re
import unicodedata
from typing import Any
from urllib.parse import quote_plus, unquote

import httpx
from bs4 import BeautifulSoup
from ddgs import DDGS
from ddgs.exceptions import DDGSException

from tools.urlguard import is_allowed_url

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


# Tested from GitHub's servers on 26 December 2026 with 16 searches for 8 players:
# Yahoo answered 11, and 60 of its 77 results named the player. The other engines
# answered nothing, or gave links that do not work. They stay as a quick second try,
# because that can differ from server to server.
_ENGINES = ("yahoo", "duckduckgo,startpage,brave")


# The only sites that a report may use and list. The model never sees a result from
# another site, so it cannot repeat a claim that the report does not show a source for.
SOURCE_SITES = [
    "basketball-reference.com",
    "sports-reference.com",
    "espn.com",
    "nbadraft.net",
    "tankathon.com",
    "nbascoutinglive.com",
    "realgm.com",
    "hoopshype.com",
    "draftexpress.com",
    "247sports.com",
    "rivals.com",
    "on3.com",
    "wikipedia.org",
    "nba.com",
    "euroleague.net",
    "fiba.basketball",
    "proballers.com",
    "nbadraftroom.com",
    "draftsite.com",
    "thedraftreview.com",
    "si.com",
    "bleacherreport.com",
    "theathletic.com",
    "cbssports.com",
    "usatoday.com",
    "washingtonpost.com",
    "latimes.com",
    "nypost.com",
    "hoopsmatic.com",
]


def squash(text: str) -> str:
    """Letters and digits only, without accents: "V.J. Dëmin" becomes "vjdemin"."""
    plain = unicodedata.normalize("NFKD", unquote(text)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", plain.lower())


def names_player(player_name: str, *texts: Any) -> bool:
    """True when one of the texts holds the player's full name.

    A search for Jalen Williams also returns pages about Jalen Green and the name Jalen.
    """
    name = squash(player_name)
    return bool(name) and any(name in squash(str(text or "")) for text in texts)


def _run_ddgs_search(query: str, engine: str) -> list[dict[str, Any]]:
    try:
        return DDGS(timeout=5).text(query, backend=engine, max_results=10)
    except DDGSException:  # also raised when there are no results
        return []


async def _html_fallback_search(query: str, max_results: int) -> list[dict[str, Any]]:
    url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
    try:
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=True) as client:
            response = await client.get(url, headers=_HEADERS)
            if response.status_code != 200 or not response.text:
                return []
        soup = BeautifulSoup(response.text, "html.parser")
        parsed: list[dict[str, Any]] = []
        for node in soup.select(".result"):
            if len(parsed) >= max_results:
                break
            link = node.select_one(".result__a")
            if link is None:
                continue
            title = link.get_text(" ", strip=True)
            href = link.get("href")
            snippet_node = node.select_one(".result__snippet")
            snippet = snippet_node.get_text(" ", strip=True) if snippet_node else ""
            if not title or not href:
                continue
            parsed.append({"title": title, "url": href, "snippet": snippet})
        return parsed
    except Exception:
        return []


async def search(query: str, max_results: int = 8, about: str = "") -> list[dict[str, Any]]:
    """Search the web. With `about`, keep only trusted pages that name that player."""
    if not query or max_results <= 0:
        return []

    def usable(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            r for r in results
            if r["title"] and r["url"].startswith(("http://", "https://"))
            and (not about or (
                is_allowed_url(r["url"], SOURCE_SITES)
                and names_player(about, r["title"], r["url"], r["snippet"])
            ))
        ][:max_results]

    try:
        loop = asyncio.get_running_loop()
        for engine in _ENGINES:
            raw = await loop.run_in_executor(None, _run_ddgs_search, query, engine)
            found = usable([
                {"title": r.get("title") or "", "url": r.get("href") or "", "snippet": r.get("body") or ""}
                for r in raw
            ])
            if found:
                return found
        found = usable(await _html_fallback_search(query, 10))
        if not found:
            print(f"Warning: web_search found nothing usable for query: {query}")
        return found
    except Exception:
        return []
