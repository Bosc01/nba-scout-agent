"""Identity eval harness: runs the live agent against a ground-truth roster
and writes a dated, reproducible scorecard.

Usage (from backend/):

    python -m evals.run_evals --limit 8

Cost note: every player is one real agent run (about $0.04 of
Anthropic API usage). There is no hosting cost: nothing here touches the
deployed service. Keep --limit small for casual runs.

Scoring:
- wrong_player (HARD FAIL): the reported name does not match the roster name.
- team: "match" when the report names the team the player is on now, "past"
  when it names only an earlier team, "mismatch" when it names neither,
  "missing" when it names none, and "unscored" when the roster has no
  confirmed current team.
- completeness: fraction of key report fields that are non-null.
- latency and confidence are recorded per player.

Caches are force-disabled so every run exercises the live research path.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents import scout as scout_mod  # noqa: E402
from agents.scout import DataRefusal, ScoutAgent  # noqa: E402
from evals.number_check import check_numbers  # noqa: E402

EVALS_DIR = Path(__file__).resolve().parent
RESULTS_DIR = EVALS_DIR / "results"
REPO_ROOT = EVALS_DIR.parent.parent
EVALS_MD = REPO_ROOT / "EVALS.md"

KEY_FIELDS = [
    ("player_name",), ("position",), ("age",), ("team",),
    ("physical", "height"), ("physical", "weight"), ("physical", "wingspan"),
    ("stats", "pts"), ("stats", "reb"), ("stats", "ast"),
    ("stats", "fg_pct"), ("stats", "three_pct"), ("stats", "ft_pct"),
    ("stats", "games"), ("stats", "minutes"),
    ("nba_comp", "name"), ("nba_comp", "reasoning"),
    ("confidence_notes",), ("sources",),
]


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower().strip(), b.lower().strip()).ratio()


def _name_ok(expected: str, reported: str | None) -> bool:
    if not reported:
        return False
    return _ratio(expected, reported) >= 0.85


def _team_verdict(aliases: list[str], reported: str | None) -> str:
    if not reported or not str(reported).strip():
        return "missing"
    r = str(reported).lower()
    for alias in aliases:
        a = alias.lower()
        if a in r or r in a or _ratio(a, r) >= 0.6:
            return "match"
    return "mismatch"


def _names_team(names: list[str] | None, reported: str) -> bool:
    """True when one of the names appears in the report as whole words.

    Whole words, because "Texas" is not Texas A&M.
    """
    return any(
        re.search(rf"(?<!\w){re.escape(name)}(?!\w)", reported, re.IGNORECASE)
        for name in names or []
    )


def team_check(entry: dict, reported: str | None) -> str:
    """Score the reported team against where the player is now."""
    if not entry["current_team"]:
        return "unscored"
    text = str(reported or "").strip()
    if not text:
        return "missing"
    if _names_team(entry["current_team"], text):
        return "match"
    return "past" if _names_team(entry["past_teams"], text) else "mismatch"


def _completeness(report: dict) -> float:
    non_null = 0
    for path in KEY_FIELDS:
        node = report
        for key in path:
            node = (node or {}).get(key) if isinstance(node, dict) else None
        if node not in (None, "", [], {}):
            non_null += 1
    return round(non_null / len(KEY_FIELDS), 3)


def _disable_caches() -> None:
    """Evals must always exercise the live research path."""
    scout_mod._report_cache.clear()

    async def _read_nothing(*args, **kwargs):
        return None

    async def _write_nothing(*args, **kwargs):
        return None

    scout_mod.get_cached_report = _read_nothing
    scout_mod.set_cached_report = _write_nothing
    scout_mod.redis_cache.get_json = _read_nothing
    scout_mod.redis_cache.set_json = _write_nothing


# USD per million tokens for claude-sonnet-5-5, from
# https://platform.claude.com/docs/en/about-claude/pricing, read on 2026-12-26.
PRICE_IN, PRICE_OUT = 2.0, 10.0


def _record_calls(agent: ScoutAgent, row: dict, tool_results: list) -> None:
    """Keep what each run cost and what each tool said, so a bad row can be explained."""
    row["cost_usd"] = 0.0
    row["tools"] = []
    create, run_tool = agent.client.messages.create, agent._run_tool_inner

    async def metered_create(**kwargs):
        response = await create(**kwargs)
        usage = response.usage
        cost = usage.input_tokens * PRICE_IN + usage.output_tokens * PRICE_OUT
        row["cost_usd"] = round(row["cost_usd"] + cost / 1_000_000, 4)
        return response

    async def recorded_tool(tool_name, tool_input):
        result = await run_tool(tool_name=tool_name, tool_input=tool_input)
        tool_results.append(result)
        call = {"tool": tool_name}
        if isinstance(result, list):
            sites = [urlparse(r.get("url") or "").hostname for r in result]
            call |= {"query": tool_input.get("query"), "results": len(result), "sites": sites}
        else:
            call |= {k: result.get(k) for k in ("status", "team", "season")}
        row["tools"].append(call)
        return result

    agent.client.messages.create = metered_create
    agent._run_tool_inner = recorded_tool


async def _run_one(entry: dict, saved: list[dict]) -> dict:
    name = entry["name"]
    start = time.perf_counter()
    row: dict = {"name": name}
    steps: list[dict] = []
    tool_results: list = []

    async def keep_step(event: dict) -> None:
        steps.append({"t": round(time.perf_counter() - start, 1)} | event)

    try:
        agent = ScoutAgent()
        _record_calls(agent, row, tool_results)
        report = await agent.generate_report(name, progress_cb=keep_step)
        saved.append({"name": name, "steps": steps, "report": report})
        row["latency_s"] = round(time.perf_counter() - start, 2)
        row["reported_name"] = report.get("player_name")
        row["reported_team"] = report.get("team")
        row["season"] = report.get("season")
        row["confidence"] = report.get("confidence")
        row["completeness"] = _completeness(report)
        row["numbers_checked"], row["numbers_not_in_tools"] = check_numbers(report, tool_results)
        row["wrong_player"] = not _name_ok(name, report.get("player_name"))
        row["team"] = team_check(entry, report.get("team"))
        row["error"] = None
    except DataRefusal as exc:
        # Declining on stale or missing data is the agent working as designed.
        row["latency_s"] = round(time.perf_counter() - start, 2)
        row["wrong_player"] = None
        row["team"] = None
        row["error"] = None
        row["refused"] = str(exc)
    except Exception as exc:
        row["latency_s"] = round(time.perf_counter() - start, 2)
        row["wrong_player"] = None
        row["team"] = None
        row["error"] = f"{type(exc).__name__}: {exc}"
    return row


# Runs before 2026-12-26 did not record their model. All of them used this one.
FIRST_MODEL = "claude-sonnet-4-6"


def _team_counts(summary: dict) -> str:
    if "team_past" not in summary:
        return f"{summary['team_match']} / {summary['team_mismatch']} / {summary['team_missing']} (old check)"
    keys = ("team_match", "team_past", "team_mismatch", "team_missing")
    return " / ".join(str(summary[k]) for k in keys)


def _number_counts(summary: dict) -> str:
    if "numbers_checked" not in summary:
        return "--"
    return f"{summary['numbers_not_in_tools']} of {summary['numbers_checked']}"


def _commit() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=EVALS_DIR
    )
    return result.stdout.strip() or "unknown"


def _write_scoreboard(all_runs: list[dict]) -> None:
    latest = all_runs[-1]
    lines = [
        "# Eval Scorecard",
        "",
        "Dated, reproducible identity evals for the scout agent, run with",
        "`cd backend && python -m evals.run_evals` against the ground-truth",
        "roster in `backend/evals/roster.json`. A **wrong-player** result means",
        "the agent reported a different person than asked. A team is right only if",
        "the report names the team the player is on now. An earlier team counts as",
        "**past**. Runs before 2026-12-24 also accepted earlier teams as right, so",
        "their team columns cannot be compared with later ones.",
        "",
        "The last column counts the numbers in the written sentences that no tool",
        "returned. A number that the model worked out itself, such as a difference",
        "between two seasons, counts too. Single digits and years are not checked.",
        "",
        "## Run history",
        "",
        "| Date (UTC) | Model | Players | Wrong player | Team right / past / wrong / missing | Refused | Errors | Mean latency | Mean completeness | Numbers not in the data |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for run in all_runs:
        s = run["summary"]
        lines.append(
            f"| {run['date']} | {run.get('model', FIRST_MODEL)} | {s['players']} | **{s['wrong_player']}** "
            f"| {_team_counts(s)} "
            f"| {s.get('refused', '--')} | {s['errors']} | {s['mean_latency_s']}s "
            f"| {s['mean_completeness']} | {_number_counts(s)} |"
        )
    lines += [
        "",
        f"## Latest run detail ({latest['date']})",
        "",
        "| Player | Reported team | Season | Team check | Confidence | Completeness | Latency |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in latest["rows"]:
        if row.get("error"):
            lines.append(f"| {row['name']} | ERROR: {row['error']} | | | | | {row['latency_s']}s |")
            continue
        if row.get("refused"):
            lines.append(f"| {row['name']} | REFUSED: {row['refused']} | | | | | {row['latency_s']}s |")
            continue
        flag = " ⚠ WRONG PLAYER" if row["wrong_player"] else ""
        lines.append(
            f"| {row['name']}{flag} | {row.get('reported_team') or '--'} "
            f"| {row.get('season') or '--'} | {row['team']} | {row.get('confidence')} "
            f"| {row.get('completeness')} | {row['latency_s']}s |"
        )
    lines.append("")
    EVALS_MD.write_text("\n".join(lines))


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=8,
                        help="players to run (each costs about $0.03 of API usage)")
    parser.add_argument("--reports", type=Path,
                        help="also save each full report and the agent's steps to this file")
    args = parser.parse_args()

    roster = json.loads((EVALS_DIR / "roster.json").read_text())
    players = roster["players"][: args.limit]

    _disable_caches()
    print(f"Running {len(players)} evals (live agent runs, caches disabled)…")

    rows: list[dict] = []
    saved: list[dict] = []
    for i, entry in enumerate(players, start=1):
        row = await _run_one(entry, saved)
        rows.append(row)
        status = "ERROR" if row.get("error") else "REFUSED" if row.get("refused") else (
            "WRONG PLAYER" if row["wrong_player"] else f"ok/{row['team']}"
        )
        print(f"  [{i}/{len(players)}] {entry['name']:24s} {status:14s} {row['latency_s']}s")

    scored = [r for r in rows if not r.get("error") and not r.get("refused")]
    summary = {
        "players": len(rows),
        "wrong_player": sum(1 for r in scored if r["wrong_player"]),
        "team_match": sum(1 for r in scored if r["team"] == "match"),
        "team_past": sum(1 for r in scored if r["team"] == "past"),
        "team_unscored": sum(1 for r in scored if r["team"] == "unscored"),
        "team_mismatch": sum(1 for r in scored if r["team"] == "mismatch"),
        "team_missing": sum(1 for r in scored if r["team"] == "missing"),
        "refused": sum(1 for r in rows if r.get("refused")),
        "errors": sum(1 for r in rows if r.get("error")),
        "cost_usd": round(sum(r.get("cost_usd", 0) for r in rows), 4),
        "mean_latency_s": round(statistics.mean(r["latency_s"] for r in rows), 1) if rows else 0,
        "mean_completeness": round(
            statistics.mean(r["completeness"] for r in scored), 3
        ) if scored else 0,
        "numbers_checked": sum(r["numbers_checked"] for r in scored),
        "numbers_not_in_tools": sum(len(r["numbers_not_in_tools"]) for r in scored),
    }

    run_record = {
        "date": datetime.now(UTC).strftime("%Y-%m-%d %H:%M"),
        "code_commit": _commit(),
        "model": ScoutAgent.MODEL,
        "roster_verified_as_of": roster.get("verified_as_of"),
        "summary": summary,
        "rows": rows,
    }

    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H%M")
    (RESULTS_DIR / f"{stamp}.json").write_text(json.dumps(run_record, indent=2))

    if args.reports:
        args.reports.write_text(json.dumps(
            {"date": run_record["date"], "code_commit": run_record["code_commit"], "runs": saved}, indent=1
        ) + "\n")

    history = []
    for path in sorted(RESULTS_DIR.glob("*.json")):
        try:
            history.append(json.loads(path.read_text()))
        except Exception:
            continue
    _write_scoreboard(history)

    print(f"\nSummary: {json.dumps(summary)}")
    print(f"Scorecard written to {EVALS_MD}")
    return 1 if (summary["wrong_player"] or summary["errors"]) else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
