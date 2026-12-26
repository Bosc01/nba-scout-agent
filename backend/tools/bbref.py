from __future__ import annotations

import asyncio
import re
import time
import unicodedata
from datetime import UTC, datetime
from urllib.parse import quote_plus, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup, Comment

from db import redis_cache
from tools.search import names_player, search
from tools.urlguard import UnsafeURLError, is_allowed_url, safe_get

_SR_DOMAINS = {"basketball-reference.com", "sports-reference.com"}
_ESPN_DOMAINS = {"espn.com"}

# Sports Reference enforces roughly 20 requests/minute and bans repeat
# violators. One process-wide lock spaces every SR request ~3s apart.
_SR_LOCK = asyncio.Lock()
_SR_SPACING_SECONDS = 3.0
_last_sr_request = 0.0

_HTML_CACHE_TTL_OK = 21600  # 6 hours for successful pages
_HTML_CACHE_TTL_MISS = 86400  # 24 hours for 404s (slug does not exist)

_HEADERS = {
    # Real identifying UA per Sports Reference's bot policy, not a spoofed browser.
    "User-Agent": "NBAScoutBot/1.0 (+https://nbascout.app)",
    "Accept-Language": "en-US,en;q=0.9",
}

_TOTAL_ROW_TEAMS = {"TOT", "2TM", "3TM", "4TM", "5TM"}


def season_is_current(season: str | None, as_of: datetime) -> bool | None:
    """False when the season started before the previous calendar year.

    None when there is no parseable season, which is unknown, not stale.
    Loose on purpose: in October 2026 both 2025-26 and 2026-27 pass.
    """
    match = re.match(r"\s*(\d{4})", season or "")
    if not match:
        return None
    return int(match.group(1)) >= as_of.year - 1


def _empty_result() -> dict:
    return {
        "status": None,
        "http_status": None,
        "error": None,
        "player_name": None,
        "birth_date": None,
        "position": None,
        "height": None,
        "weight": None,
        "team": None,
        "season": None,
        "pts": None,
        "reb": None,
        "ast": None,
        "fg_pct": None,
        "three_pct": None,
        "ft_pct": None,
        "fga": None,
        "fta": None,
        "games": None,
        "minutes": None,
        "advanced": None,
        "source_url": None,
        "level": None,
        "earlier_seasons": [],
        "confidence": 0.0,
    }


def _failure(status: str, *, level: str | None = None, http_status: int | None = None,
             error: str | None = None) -> dict:
    result = _empty_result()
    result["status"] = status
    result["http_status"] = http_status
    result["error"] = error
    if level:
        result["level"] = level
    return result


def _status_for_http(code: int) -> str:
    if code in (403, 429):
        return "blocked"
    if code == 404:
        return "not_found"
    return "parse_failed"


def _to_float(value: str | None) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: str | None) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _normalize_name_tokens(name: str) -> list[str]:
    # "Dëmin" and "Jakučionis" are typed without the accents, so drop them first.
    plain = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    cleaned = re.sub(r"[^a-zA-Z\s]", " ", plain).lower()
    return [t for t in cleaned.split() if t]


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a or not b:
        return max(len(a), len(b))
    previous = list(range(len(b) + 1))
    for i, ch_a in enumerate(a, start=1):
        current = [i]
        for j, ch_b in enumerate(b, start=1):
            cost = 0 if ch_a == ch_b else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return previous[-1]


def _is_same_player(requested_name: str, found_name: str) -> bool:
    """Same last name plus a genuinely matching first name.

    First-initial-only matching let 'Jalen Williams' pass for 'Jaylen Williams'
    and 'Marcus Johnson' for 'Michael Johnson'. Now the first name must be
    equal, a nickname-style prefix (Cam/Cameron), or within edit-distance
    similarity > 0.9 — which one-letter variants of short names fail.
    """
    req_tokens = _normalize_name_tokens(requested_name)
    found_tokens = _normalize_name_tokens(found_name)
    if not req_tokens or not found_tokens:
        return False
    if req_tokens[-1] != found_tokens[-1]:
        return False
    first_req, first_found = req_tokens[0], found_tokens[0]
    if first_req == first_found:
        return True
    shorter, longer = sorted((first_req, first_found), key=len)
    if len(shorter) >= 3 and longer.startswith(shorter):
        return True
    distance = _levenshtein(first_req, first_found)
    similarity = 1 - distance / max(len(first_req), len(first_found))
    return similarity > 0.9


def _url_matches_requested_player(url: str, requested_name: str) -> bool:
    """Match the final path segment against the requested name.

    The old check passed when the last name appeared anywhere in the URL,
    which any query string can satisfy. Now the slug itself must encode the
    name in one of the two known formats:
    - Sports Reference CBB: first-last-1.html
    - Basketball Reference: lastxfir01.html (last[:5] + first[:2])
    """
    tokens = _normalize_name_tokens(requested_name)
    if len(tokens) < 2:
        return False
    first = tokens[0]
    last_candidates = {tokens[-1], "-".join(tokens[1:])}
    try:
        segment = urlparse(url).path.rstrip("/").split("/")[-1].lower()
    except ValueError:
        return False
    segment = segment.removesuffix(".html")
    for last in last_candidates:
        if segment.startswith(f"{first}-{last}"):
            return True
        prefix = last.replace("-", "")[:5]
        bare = segment.replace("-", "")
        if bare.startswith(prefix) and bare[len(prefix):len(prefix) + 2] == first[:2]:
            return True
    return False


async def _sr_get(client: httpx.AsyncClient, url: str) -> tuple[int, str, str, str | None]:
    """Throttled, allowlisted, Redis-cached GET for Sports Reference pages.

    Returns (status_code, body_text, final_url, fetched_at). fetched_at is
    when the page actually left Sports Reference, which for a cache hit can
    be hours ago; None for cache entries written before it was recorded.
    """
    global _last_sr_request
    cache_key = f"html:{url}"
    cached = await redis_cache.get_json(cache_key)
    if cached is not None:
        return int(cached["status"]), cached["text"], cached["final_url"], cached.get("fetched_at")

    async with _SR_LOCK:
        wait = _SR_SPACING_SECONDS - (time.monotonic() - _last_sr_request)
        if wait > 0:
            await asyncio.sleep(wait)
        response = await safe_get(client, url, _SR_DOMAINS, headers=_HEADERS)
        _last_sr_request = time.monotonic()

    if response.status_code == 429:
        retry_after = _to_int(response.headers.get("retry-after"))
        if retry_after and 0 < retry_after <= 15:
            await asyncio.sleep(retry_after)
            async with _SR_LOCK:
                response = await safe_get(client, url, _SR_DOMAINS, headers=_HEADERS)
                _last_sr_request = time.monotonic()

    status, text, final_url = response.status_code, response.text, str(response.url)
    fetched_at = datetime.now(UTC).isoformat()
    if status == 200:
        await redis_cache.set_json(
            cache_key,
            {"status": status, "text": text, "final_url": final_url, "fetched_at": fetched_at},
            _HTML_CACHE_TTL_OK,
        )
    elif status == 404:
        await redis_cache.set_json(
            cache_key,
            {"status": status, "text": "", "final_url": final_url, "fetched_at": fetched_at},
            _HTML_CACHE_TTL_MISS,
        )
    return status, text, final_url, fetched_at


def _row_season(row) -> str | None:
    cell = row.find(["th", "td"], {"data-stat": "year_id"}) or row.find(
        ["th", "td"], {"data-stat": "season"}
    )
    if cell is None:
        return None
    return cell.get_text(strip=True) or None


def _row_team(row) -> str | None:
    cell = row.find("td", {"data-stat": "team_name_abbr"}) or row.find(
        "td", {"data-stat": "team_id"}
    )
    if cell is None:
        return None
    return cell.get_text(strip=True) or None


def _row_stat(row, *names: str) -> str | None:
    for name in names:
        cell = row.find("td", {"data-stat": name})
        text = cell.get_text(strip=True) if cell else ""
        if text and text != "--":
            return text
    return None


def _find_season_rows(soup: BeautifulSoup, table_ids: list[str]) -> list:
    """The rows of a stats table, one or more a season, oldest first. Empty without a table."""
    table = None
    for table_id in table_ids:
        table = soup.find("table", {"id": table_id})
        if table is not None:
            break

    # Sports Reference often wraps tables in HTML comments; parse those too.
    if table is None:
        for comment in soup.find_all(string=lambda t: isinstance(t, Comment)):
            comment_str = str(comment)
            for table_id in table_ids:
                if table_id in comment_str:
                    comment_soup = BeautifulSoup(comment_str, "html.parser")
                    found = comment_soup.find("table", {"id": table_id})
                    if found is not None:
                        table = found
                        break
            if table is not None:
                break

    tbody = table.find("tbody") if table is not None else None
    if tbody is None:
        return []

    valid_rows = []
    for row in tbody.find_all("tr"):
        classes = row.get("class", [])
        if "thead" in classes or "partial_table" in classes:
            continue
        row_text = row.get_text(" ", strip=True).lower()
        if "did not play" in row_text:
            continue
        valid_rows.append(row)

    return valid_rows


def _whole_season(rows: list, season: str):
    """The row for a season. The combined row wins over a split for one team."""
    season_rows = [r for r in rows if _row_season(r) == season]
    for row in season_rows:
        if (_row_team(row) or "").upper() in _TOTAL_ROW_TEAMS:
            return row
    return season_rows[-1]


def _extract_stats_from_table(
    soup: BeautifulSoup, table_ids: list[str]
) -> tuple[dict | None, str | None, str | None]:
    """Parse the newest season row from a stats table.

    Returns (stats, team, season). stats is None when no table matched at
    all, a parse failure the caller must surface, as opposed to a real
    table with missing values.
    """
    valid_rows = _find_season_rows(soup, table_ids)
    if not valid_rows:
        return None, None, None

    latest_season = _row_season(valid_rows[-1])
    candidate = _whole_season(valid_rows, latest_season) if latest_season else valid_rows[-1]

    def get_stat(stat_name: str) -> str | None:
        return _row_stat(candidate, stat_name)

    team = _row_team(candidate)
    stats = {
        "pts": _to_float(get_stat("pts_per_g")),
        "reb": _to_float(get_stat("trb_per_g")),
        "ast": _to_float(get_stat("ast_per_g")),
        "fg_pct": _to_float(get_stat("fg_pct")),
        "three_pct": _to_float(get_stat("fg3_pct")),
        "ft_pct": _to_float(get_stat("ft_pct")),
        "fga": _to_float(get_stat("fga_per_g") or get_stat("fga")),
        "fta": _to_float(get_stat("fta_per_g") or get_stat("fta")),
        "games": _to_int(get_stat("games") or get_stat("g")),
        "minutes": _to_float(get_stat("mp_per_g")),
    }
    return stats, team, _row_season(candidate)


# With less play than this in a season, rate stats say nothing. One player had a
# PER of 100.1 after one minute.
MIN_MINUTES_FOR_ADVANCED = 100


def _advanced_stats(soup: BeautifulSoup, table_id: str, season: str | None) -> dict | None:
    """The advanced stats for one season. None when the page has none for it, or the
    player has hardly played."""
    rows = [r for r in _find_season_rows(soup, [table_id]) if _row_season(r) == season]
    if not season or not rows:
        return None
    row = _whole_season(rows, season)
    if (_to_float(_row_stat(row, "mp")) or 0) < MIN_MINUTES_FOR_ADVANCED:
        return None
    usage = _to_float(_row_stat(row, "usg_pct"))
    stats = {
        "ts_pct": _to_float(_row_stat(row, "ts_pct")),
        # The page writes 31.0 here, but .612 for true shooting.
        "usg_pct": round(usage / 100, 3) if usage is not None else None,
        "bpm": _to_float(_row_stat(row, "bpm")),
        "per": _to_float(_row_stat(row, "per")),
    }
    return stats if any(v is not None for v in stats.values()) else None


def _earlier_seasons(soup: BeautifulSoup, table_ids: list[str], newest: str | None) -> list[dict]:
    """The basics of each season before the newest one, so that a player with a history
    is not judged on one game."""
    rows = _find_season_rows(soup, table_ids)
    seasons = dict.fromkeys(s for s in map(_row_season, rows) if s and s != newest)
    earlier = []
    for season in seasons:
        row = _whole_season(rows, season)
        earlier.append({
            "season": season,
            "team": _row_team(row),
            "games": _to_int(_row_stat(row, "games", "g")),
            "pts": _to_float(_row_stat(row, "pts_per_g")),
            "reb": _to_float(_row_stat(row, "trb_per_g")),
            "ast": _to_float(_row_stat(row, "ast_per_g")),
        })
    return earlier[-4:]


def _extract_page_name(soup: BeautifulSoup, fallback: str) -> str:
    name_tag = soup.find("h1", {"itemprop": "name"}) or soup.find("h1")
    if name_tag:
        text = name_tag.get_text(" ", strip=True)
        if text:
            return re.sub(
                r"\s+(?:College\s+|High\s+School\s+)?Stats\b.*", "", text, flags=re.IGNORECASE
            ).strip()
    title_tag = soup.find("title")
    if title_tag:
        raw_title = title_tag.get_text(" ", strip=True)
        cleaned = re.sub(
            r"\s+(?:College\s+|High\s+School\s+)?Stats\b.*", "", raw_title, flags=re.IGNORECASE
        ).strip()
        if cleaned:
            return cleaned
    return fallback


def _score_confidence(result: dict) -> float:
    score_fields = [
        result["player_name"], result["position"], result["height"],
        result["weight"], result["team"], result["pts"], result["reb"],
        result["ast"], result["fg_pct"], result["three_pct"],
        result["ft_pct"], result["games"], result["minutes"],
    ]
    return round(sum(v is not None for v in score_fields) / 13, 3)


def _build_result(
    *, name: str, position: str | None, height: str | None, weight: str | None,
    team: str | None, season: str | None, stats: dict, source_url: str, level: str,
    fetched_at: str | None, earlier_seasons: list[dict],
) -> dict:
    result = _empty_result()
    result.update(
        {
            "fetched_at": fetched_at,
            "status": "ok",
            "http_status": 200,
            "player_name": name,
            "position": position,
            "height": height,
            "weight": weight,
            "team": team,
            "season": season,
            "pts": stats["pts"],
            "reb": stats["reb"],
            "ast": stats["ast"],
            "fg_pct": stats["fg_pct"],
            "three_pct": stats["three_pct"],
            "ft_pct": stats["ft_pct"],
            "fga": stats.get("fga"),
            "fta": stats.get("fta"),
            "games": stats["games"],
            "minutes": stats["minutes"],
            "source_url": source_url,
            "level": level,
            "earlier_seasons": earlier_seasons,
        }
    )
    result["confidence"] = _score_confidence(result)
    return result


def _parse_meta_bio(soup: BeautifulSoup, *, team_label: str) -> tuple[
    str | None, str | None, str | None, str | None
]:
    meta = soup.find("div", {"id": "meta"})
    position = height = weight = team = None
    if meta is not None:
        for p_tag in meta.find_all("p"):
            text = p_tag.get_text(" ", strip=True)
            if position is None and "Position" in text:
                match = re.search(r"Position\s*:\s*([A-Za-z\-\s/]+)", text)
                if match:
                    position = match.group(1).strip()
            if height is None:
                h_match = re.search(r"(\d-\d{1,2})", text)
                if h_match:
                    height = h_match.group(1)
            if weight is None:
                w_match = re.search(r"(\d{2,3}lb)", text)
                if w_match:
                    weight = w_match.group(1)
            if team is None:
                # "High School:" comes first on a college page and is not the school.
                t_match = re.search(
                    rf"(?<!High )\b{team_label}\s*:\s*([A-Za-z0-9\.\-\s'&]+)", text
                )
                if t_match:
                    team = t_match.group(1).strip()
            if team is None and team_label == "Team" and re.search(r"\bCollege\s*:", text):
                c_match = re.search(r"\bCollege\s*:\s*([A-Za-z0-9\.\-\s'&]+)", text)
                if c_match:
                    team = c_match.group(1).strip()
    return position, height, weight, team


def _birth_date(soup: BeautifulSoup) -> str | None:
    """The date on the player's page, such as "2006-12-21"."""
    tag = soup.find(attrs={"data-birth": re.compile(r"^\d{4}-\d{2}-\d{2}$")})
    return tag["data-birth"] if tag else None


async def get_player_stats(player_name: str) -> dict:
    if not player_name.strip():
        return _failure("not_found", level="pro", error="empty player name")

    player_page_pattern = re.compile(r"/players/[a-z]/[a-z0-9'\-]+\.html")

    try:
        search_url = (
            "https://www.basketball-reference.com/search/search.fcgi?search="
            f"{quote_plus(player_name)}"
        )
        async with httpx.AsyncClient(timeout=10.0) as client:
            status, body, final_url, fetched_at = await _sr_get(client, search_url)
            if status != 200:
                return _failure(_status_for_http(status), level="pro", http_status=status,
                                error=f"search returned HTTP {status}")

            player_url = final_url
            player_html = body

            if not player_page_pattern.search(final_url):
                soup_search = BeautifulSoup(body, "html.parser")
                found_link = None
                for a_tag in soup_search.find_all("a", href=True):
                    href = a_tag["href"]
                    if player_page_pattern.search(href):
                        found_link = urljoin("https://www.basketball-reference.com", href)
                        break
                if not found_link:
                    return _failure("not_found", level="pro", http_status=200,
                                    error="no player link in search results")
                status, player_html, player_url, fetched_at = await _sr_get(client, found_link)
                if status != 200:
                    return _failure(_status_for_http(status), level="pro", http_status=status,
                                    error=f"player page returned HTTP {status}")
                if not _url_matches_requested_player(player_url, player_name):
                    return _failure("not_found", level="pro", http_status=200,
                                    error="search landed on a different player")

        soup = BeautifulSoup(player_html, "html.parser")
        name = _extract_page_name(soup, player_name)
        if not _is_same_player(player_name, name):
            return _failure("not_found", level="pro", http_status=200,
                            error=f"page belongs to '{name}', not '{player_name}'")

        position, height, weight, team = _parse_meta_bio(soup, team_label="Team")
        stats, stats_team, season = _extract_stats_from_table(
            soup, ["per_game_stats", "per_game"]
        )
        if stats is None:
            return _failure("parse_failed", level="pro", http_status=200,
                            error="per-game table not found; markup may have changed")
        if team is None and stats_team is not None:
            team = stats_team

        result = _build_result(
            name=name, position=position, height=height, weight=weight, team=team,
            season=season, stats=stats, source_url=player_url, level="pro",
            fetched_at=fetched_at,
            earlier_seasons=_earlier_seasons(soup, ["per_game_stats", "per_game"], season),
        )
        return result | {
            "birth_date": _birth_date(soup),
            "advanced": _advanced_stats(soup, "advanced", season),
        }
    except UnsafeURLError as exc:
        return _failure("parse_failed", level="pro", error=str(exc))
    except Exception as exc:
        return _failure("parse_failed", level="pro", error=str(exc))


def _cbb_direct_urls(player_name: str) -> list[str]:
    """Build candidate Sports Reference CBB player URLs from a name."""
    tokens = _normalize_name_tokens(player_name)
    if len(tokens) < 2:
        return []
    first = tokens[0]
    last = "-".join(tokens[1:])
    base = f"https://www.sports-reference.com/cbb/players/{first}-{last}"
    return [f"{base}-1.html", f"{base}-2.html"]


async def get_college_stats(player_name: str) -> dict:
    if not player_name.strip():
        return _failure("not_found", level="college", error="empty player name")

    try:
        player_url: str | None = None
        player_html: str | None = None
        fetched_at: str | None = None
        blocked_status: int | None = None

        async with httpx.AsyncClient(timeout=10.0) as client:
            # Fast path: canonical slug URLs. The page name (h1/title) is the
            # verification — never the URL, which just echoes the input name.
            # When both -1 and -2 exist the slug is ambiguous between two
            # players; fall through to search rather than guessing.
            direct_urls = _cbb_direct_urls(player_name)
            direct_hits: list[tuple[str, str, str | None]] = []
            for direct_url in direct_urls:
                status, body, final_url, page_fetched_at = await _sr_get(client, direct_url)
                if status in (403, 429):
                    blocked_status = status
                    break
                if status == 200:
                    direct_hits.append((final_url, body, page_fetched_at))
            if blocked_status is not None:
                return _failure("blocked", level="college", http_status=blocked_status,
                                error=f"Sports Reference returned HTTP {blocked_status}")
            if len(direct_hits) == 1:
                candidate_url, candidate_html, candidate_fetched_at = direct_hits[0]
                candidate_soup = BeautifulSoup(candidate_html, "html.parser")
                page_name = _extract_page_name(candidate_soup, "")
                # A matching name on an old-era page is a namesake, not the
                # prospect (cameron-boozer-1 is a 1990s Troy player).
                _, _, direct_season = _extract_stats_from_table(
                    candidate_soup, ["players_per_game"]
                )
                if (
                    page_name
                    and _is_same_player(player_name, page_name)
                    and season_is_current(direct_season, datetime.now(UTC)) is not False
                ):
                    player_url, player_html = candidate_url, candidate_html
                    fetched_at = candidate_fetched_at

            # Fall back to the search redirect.
            if not player_html:
                search_url = (
                    "https://www.sports-reference.com/cbb/search/search.fcgi?search="
                    f"{quote_plus(player_name)}"
                )
                status, body, final_url, fetched_at = await _sr_get(client, search_url)
                if status != 200:
                    return _failure(_status_for_http(status), level="college",
                                    http_status=status,
                                    error=f"search returned HTTP {status}")

                player_url = final_url
                player_html = body

                if "/cbb/players/" not in final_url:
                    # Same-name players are listed oldest first with a career
                    # range like "(1991-1995)"; take the one that played last.
                    soup_search = BeautifulSoup(body, "html.parser")
                    found_link, found_year = None, -1
                    for a_tag in soup_search.find_all("a", href=True):
                        href = a_tag["href"]
                        if "/cbb/players/" in href and href.endswith(".html"):
                            item = a_tag.find_parent("div", class_="search-item")
                            years = re.search(r"\((?:\d{4}-)?(\d{4})\)",
                                              item.get_text(" ") if item else "")
                            year = int(years.group(1)) if years else 0
                            if year > found_year:
                                found_link = urljoin("https://www.sports-reference.com", href)
                                found_year = year
                    if not found_link:
                        return _failure("not_found", level="college", http_status=200,
                                        error="no player link in search results")
                    status, player_html, player_url, fetched_at = await _sr_get(client, found_link)
                    if status != 200:
                        return _failure(_status_for_http(status), level="college",
                                        http_status=status,
                                        error=f"player page returned HTTP {status}")

        soup = BeautifulSoup(player_html, "html.parser")
        name = _extract_page_name(soup, player_name)
        if name and not _is_same_player(player_name, name):
            return _failure("not_found", level="college", http_status=200,
                            error=f"page belongs to '{name}', not '{player_name}'")

        position, height, weight, team = _parse_meta_bio(soup, team_label="School")
        stats, stats_team, season = _extract_stats_from_table(soup, ["players_per_game"])
        if stats is None:
            return _failure("parse_failed", level="college", http_status=200,
                            error="players_per_game table not found; markup may have changed")
        # The newest row of the table knows about transfers. The bio lists every school.
        team = stats_team or team

        result = _build_result(
            name=name, position=position, height=height, weight=weight, team=team,
            season=season, stats=stats, source_url=player_url or "", level="college",
            fetched_at=fetched_at,
            earlier_seasons=_earlier_seasons(soup, ["players_per_game"], season),
        )
        return result | {"advanced": _advanced_stats(soup, "players_advanced", season)}
    except UnsafeURLError as exc:
        return _failure("parse_failed", level="college", error=str(exc))
    except Exception as exc:
        return _failure("parse_failed", level="college", error=str(exc))


# ---------------------------------------------------------------------------
# Wingspan
# ---------------------------------------------------------------------------

_QUOTES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u2032": "'", "\u201d": '"', "\u201c": '"', "\u2033": '"'})
_FRACTIONS = {"\u00bc": ".25", "\u00bd": ".5", "\u00be": ".75"}
_LENGTH = (
    r"(?<![\d.])(?:(?P<ft>\d)\s*(?:'|-?\s*f(?:ee|oo)t\b|-(?=\d))[\s-]*(?P<inch>\d{1,2}(?:\.\d+)?)?"
    r"|(?P<total>\d{2,3}(?:\.\d+)?)(?=\s*-?\s*inch)"
    r"|(?P<decimal>\d\.\d+)(?=\s*-?\s*f(?:ee|oo)?t\b))"
)
_SPAN = r"wing[\s-]?span"
# The length has to stand right next to the word, so that a height is never taken.
_WINGSPAN = (
    re.compile(_LENGTH + r"(?:\s*\"|\s*-?\s*inch(?:es)?|\s*-?\s*f(?:ee|oo)?t)?\s+" + _SPAN, re.IGNORECASE),
    re.compile(_SPAN + r"(?:\s+(?:of|is|was|at|measured|measures))*[\s:]*" + _LENGTH, re.IGNORECASE),
)


def _parse_wingspan_from_text(text: str) -> str | None:
    """Read a wingspan such as '7-1' or '6-9.75' from a sentence."""
    text = re.sub(r"\s*([\u00bc-\u00be])", lambda m: _FRACTIONS[m[1]], text.translate(_QUOTES))
    for pattern in _WINGSPAN:
        for m in pattern.finditer(text):
            if m["ft"]:
                inches = int(m["ft"]) * 12 + float(m["inch"] or 0)
                if float(m["inch"] or 0) >= 12:
                    continue
            else:
                inches = float(m["total"]) if m["total"] else float(m["decimal"]) * 12
            if 60 <= inches <= 110:
                return f"{int(inches // 12)}-{inches % 12:g}"
    return None


def _wingspan_inches(wingspan: str) -> float:
    feet, inches = wingspan.split("-")
    return int(feet) * 12 + float(inches)


def _agreed_wingspan(player_name: str, results: list[dict]) -> tuple[str, str] | None:
    """Return the player's wingspan and its source, or None when the pages disagree.

    A page about one player often gives the wingspan of another. So the player's
    full name has to be in the same sentence or in the address of the page.
    """
    found: list[tuple[str, str, str]] = []
    for item in results:
        url = item.get("url") or ""
        for sentence in re.split(r"(?<=[.!?])\s+|\s\u00b7\s|\.\.\.|\u2026", item.get("snippet") or ""):
            wingspan = _parse_wingspan_from_text(sentence)
            if wingspan and names_player(player_name, sentence, url):
                found.append((wingspan, url, urlparse(url).hostname or ""))
    if not found:
        return None

    def sites_near(wingspan: str) -> int:
        size = _wingspan_inches(wingspan)
        return len({site for w, _, site in found if abs(_wingspan_inches(w) - size) <= 1})

    best = max(found, key=lambda f: sites_near(f[0]))
    against = {site for w, _, site in found if abs(_wingspan_inches(w) - _wingspan_inches(best[0])) > 1}
    return best[:2] if sites_near(best[0]) > len(against) else None


async def get_wingspan(player_name: str, team: str = "") -> dict:
    """Search the web for a player's measured wingspan."""
    for query in (f"{player_name} wingspan NBA draft combine", f"{player_name} height wingspan measurements"):
        results = await search(query=query, max_results=10, about=player_name)
        agreed = _agreed_wingspan(player_name, results)
        if agreed:
            return {"status": "ok", "wingspan": agreed[0], "source_url": agreed[1]}
    return {"status": "not_found", "wingspan": None, "source_url": None}


# ---------------------------------------------------------------------------
# ESPN fallback
# ---------------------------------------------------------------------------

def _parse_espn_stats_tables(soup: BeautifulSoup) -> dict:
    """Parse per-game stats out of ESPN's HTML stats tables.

    Handles header rows that mix th and td cells by indexing all header
    cells together, and converts whole-number percentages (46.8) to
    decimals (0.468).
    """
    target_cols = {"GP", "FG%", "3P%", "FT%", "REB", "AST", "PTS"}
    stats: dict[str, float | int | None] = {
        "pts": None, "reb": None, "ast": None,
        "fg_pct": None, "three_pct": None, "ft_pct": None,
        "games": None, "minutes": None,
    }

    for table in soup.find_all("table"):
        header_row = table.find("tr")
        if not header_row:
            continue
        all_headers = [
            c.get_text(strip=True).upper()
            for c in header_row.find_all(["th", "td"])
        ]
        if not target_cols.issubset(set(all_headers)):
            continue

        col = {h: i for i, h in enumerate(all_headers)}

        def _col(*names: str) -> int | None:
            for n in names:
                if n in col:
                    return col[n]
            return None

        # Take the newest season.
        data_rows = [
            r for r in table.find_all("tr")
            if r.find("td") and "Total" not in r.get_text()
        ]
        if not data_rows:
            continue

        def _season_start(row) -> int:
            years = re.search(r"\b(20\d{2})\b", row.find(["th", "td"]).get_text())
            return int(years.group(1)) if years else 0

        # Reversed, so the last row wins when no row names a season.
        target_row = max(reversed(data_rows), key=_season_start)
        cells = [td.get_text(strip=True) for td in target_row.find_all("td")]

        def _cell(idx: int | None) -> str | None:
            if idx is None or idx >= len(cells):
                return None
            v = cells[idx]
            return v if v and v != "--" else None

        stats["games"] = _to_int(_cell(_col("GP", "G", "GAMES")))
        stats["minutes"] = _to_float(_cell(_col("MIN", "MPG", "MP")))
        stats["pts"] = _to_float(_cell(_col("PTS", "PPG")))
        stats["reb"] = _to_float(_cell(_col("REB", "RPG", "TREB")))
        stats["ast"] = _to_float(_cell(_col("AST", "APG")))
        stats["fg_pct"] = _to_float(_cell(_col("FG%", "FGP")))
        stats["three_pct"] = _to_float(_cell(_col("3P%", "3PT%", "3FG%")))
        stats["ft_pct"] = _to_float(_cell(_col("FT%", "FTP")))

        # ESPN encodes percentages as whole numbers (e.g. 46.8 → 0.468).
        for pct_key in ("fg_pct", "three_pct", "ft_pct"):
            v = stats[pct_key]
            if isinstance(v, float) and v > 1.0:
                stats[pct_key] = round(v / 100, 4)

        if any(v is not None for v in stats.values()):
            break

    return stats


async def get_espn_college_stats(player_name: str) -> dict:
    """Fetch college stats from ESPN as a fallback when Sports Reference lacks data."""
    if not player_name.strip():
        return _failure("not_found", level="college", error="empty player name")

    try:
        # Step 1 — find the ESPN numeric player ID from search results.
        _tokens = _normalize_name_tokens(player_name)
        _expected_slug = (
            f"{_tokens[0]}-{_tokens[-1]}" if len(_tokens) >= 2 else player_name.lower()
        )

        player_id: str | None = None
        _fallback_id: str | None = None

        for query in [
            f"{player_name} site:espn.com mens-college-basketball player",
            f"{player_name} ESPN college basketball player stats",
        ]:
            for item in await search(query=query, max_results=10):
                url = str(item.get("url", ""))
                if not is_allowed_url(url, _ESPN_DOMAINS) or "player" not in url:
                    continue
                # Skip non-profile pages.
                if any(x in url for x in ["/news/", "/gamelog/", "/playbyplay/", "/game/"]):
                    continue
                m = re.search(r"/id/(\d+)", url)
                if not m:
                    continue
                # Prefer URLs whose trailing name slug matches exactly.
                path_slug = url.rstrip("/").split("/")[-1].lower()
                if path_slug == _expected_slug:
                    player_id = m.group(1)
                    break
                if _fallback_id is None:
                    _fallback_id = m.group(1)
            if player_id:
                break

        player_id = player_id or _fallback_id

        if not player_id:
            return _failure("not_found", level="college",
                            error="no ESPN player profile found in search results")

        result = _empty_result()
        result["level"] = "college"
        stats_page_url = (
            f"https://www.espn.com/mens-college-basketball/player/stats/_/id/{player_id}"
        )
        result["source_url"] = stats_page_url

        async with httpx.AsyncClient(timeout=10.0) as client:
            # Step 2a — try multiple ESPN JSON API variants.
            _api_candidates = [
                (
                    "https://site.web.api.espn.com/apis/common/v3/sports/basketball"
                    f"/mens-college-basketball/athletes/{player_id}/overview"
                ),
                (
                    "https://site.web.api.espn.com/apis/site/v2/sports/basketball"
                    f"/mens-college-basketball/athletes/{player_id}/statistics"
                ),
                (
                    "https://site.api.espn.com/apis/site/v2/sports/basketball"
                    f"/mens-college-basketball/athletes/{player_id}/statistics"
                ),
            ]
            api_data: dict = {}
            for api_url in _api_candidates:
                try:
                    _r = await safe_get(client, api_url, _ESPN_DOMAINS, headers=_HEADERS)
                    if _r.status_code == 200:
                        api_data = _r.json()
                        break
                except Exception:
                    pass
            if api_data:
                try:
                    data = api_data
                    _api_map = {
                        "gamesPlayed": "games",
                        "avgMinutes": "minutes",
                        "avgPoints": "pts",
                        "avgRebounds": "reb",
                        "avgAssists": "ast",
                        "fieldGoalPct": "fg_pct",
                        "threePointFieldGoalPct": "three_pct",
                        "freeThrowPct": "ft_pct",
                    }

                    def _walk(node: object) -> None:
                        if isinstance(node, dict):
                            name_key = node.get("name") or node.get("abbreviation", "")
                            val = node.get("value")
                            if name_key in _api_map and val is not None:
                                key = _api_map[name_key]
                                v = float(val)
                                if key in ("fg_pct", "three_pct", "ft_pct") and v > 1.0:
                                    v = round(v / 100, 4)
                                if key == "games":
                                    result[key] = int(v)
                                else:
                                    result[key] = v
                            for child in node.values():
                                _walk(child)
                        elif isinstance(node, list):
                            for item in node:
                                _walk(item)

                    _walk(data)

                    athlete = data.get("athlete", {})
                    if not result["player_name"]:
                        result["player_name"] = athlete.get("displayName") or player_name
                    if not result["position"]:
                        pos = (athlete.get("position") or {}).get("abbreviation")
                        if pos:
                            result["position"] = pos
                    if not result["height"]:
                        ht = athlete.get("height")
                        if ht:
                            feet, inches = divmod(int(ht), 12)
                            result["height"] = f"{feet}-{inches}"
                    if not result["weight"]:
                        wt = athlete.get("weight")
                        if wt:
                            result["weight"] = f"{int(wt)}lb"
                    if not result["team"]:
                        team_node = (athlete.get("team") or {})
                        result["team"] = team_node.get("displayName") or team_node.get("name")

                    if result.get("pts") is not None or result.get("games") is not None:
                        result["status"] = "ok"
                        result["http_status"] = 200
                        result["confidence"] = _score_confidence(result)
                        return result
                except Exception:
                    pass

            # Step 2b — fall back to the HTML stats page.
            page_resp = await safe_get(client, stats_page_url, _ESPN_DOMAINS, headers=_HEADERS)
            if page_resp.status_code != 200 or not page_resp.text:
                return _failure(_status_for_http(page_resp.status_code), level="college",
                                http_status=page_resp.status_code,
                                error=f"ESPN stats page returned HTTP {page_resp.status_code}")

        soup = BeautifulSoup(page_resp.text, "html.parser")
        page_text = soup.get_text(" ", strip=True)

        name_tag = soup.find("h1") or soup.find("title")
        page_name = name_tag.get_text(" ", strip=True).split("|")[0].strip() if name_tag else ""
        if page_name and not _is_same_player(player_name, page_name):
            return _failure("not_found", level="college", http_status=200,
                            error=f"page belongs to '{page_name}', not '{player_name}'")

        result["player_name"] = page_name or player_name

        pos_match = re.search(r"\b(PG|SG|SF|PF|C)\b", page_text)
        if pos_match:
            result["position"] = pos_match.group(1)
        h_match = re.search(r"(\d-\d{1,2})", page_text)
        if h_match:
            result["height"] = h_match.group(1)
        w_match = re.search(r"(\d{2,3})\s?lbs?", page_text, re.IGNORECASE)
        if w_match:
            result["weight"] = f"{w_match.group(1)}lb"

        stats = _parse_espn_stats_tables(soup)
        result.update(stats)
        result["status"] = "ok" if any(v is not None for v in stats.values()) else "parse_failed"
        result["http_status"] = 200
        if result["status"] == "parse_failed":
            result["error"] = "no recognizable stats table on ESPN page"
        result["confidence"] = _score_confidence(result)
        return result

    except UnsafeURLError as exc:
        return _failure("parse_failed", level="college", error=str(exc))
    except Exception as exc:
        return _failure("parse_failed", level="college", error=str(exc))
