"""Fill in actual results for logged reports and mark each claim hit or miss.

Two claims are scored per report:

- identity: the report describes the right player with current data. Hit
  when the name matches, the team matches a roster alias, and the season is
  no older than the one that started the year before the report was logged.
  A wrong name or a stale season is a miss whatever the team says. A report
  with no season makes no season claim. A team that matches no
  alias is left for human review, never auto-marked a miss, because aliases
  go stale after transfers and trades. A report with no team makes no
  identity claim and stays unresolved.
- draft: the projected round tier against the actual draft. Resolved by hand
  after the draft. "Too Early To Project" is an abstention and never scored.

Usage (from backend/):

    python -m evals.resolve                       # identity from evals/roster.json
    python -m evals.resolve --template todo.csv   # export unresolved claims
    python -m evals.resolve --csv todo.csv        # apply hand-entered results

CSV columns read: prediction_id, claim, actual, hit (others are ignored).
Fill actual (a team for identity; a pick number, "undrafted", or a tier for
draft) and leave hit blank to have it computed, or set hit to 1 or 0 to make
the call yourself. Rows with both blank are skipped. A hand-entered result
replaces an automatic one. Any invalid row aborts the whole file, so a typo
never writes half a batch.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.prediction_log import connect  # noqa: E402
from evals.run_evals import EVALS_DIR, _name_ok, _team_verdict  # noqa: E402

CLAIMS = ("identity", "draft")
_TIERS = ("lottery", "late first", "second", "undrafted")

_UNRESOLVED = (
    "SELECT p.* FROM predictions p WHERE NOT EXISTS ("
    " SELECT 1 FROM results r WHERE r.prediction_id = p.id AND r.claim = ?)"
    " ORDER BY p.id"
)


def draft_tier(value: object) -> str | None:
    """Normalize a pick number or tier name. None when it is neither."""
    text = str(value or "").strip().lower().removesuffix(" round")
    if text.isdigit():
        pick = int(text)
        if 1 <= pick <= 14:
            return "lottery"
        if 15 <= pick <= 30:
            return "late first"
        if 31 <= pick <= 60:
            return "second"
        return None
    return text if text in _TIERS else None


def season_current(season: str | None, logged_at: str) -> bool | None:
    match = re.match(r"\s*(\d{4})", season or "")
    if not match:
        return None
    return int(match.group(1)) >= datetime.fromisoformat(logged_at).year - 1


def identity_verdict(row: sqlite3.Row, aliases: list[str]) -> tuple[str, str]:
    """Return (verdict, actual) with verdict in hit, miss, review, no_claim."""
    if not _name_ok(row["searched_name"], row["player_name"]):
        return "miss", f"wrong player: {row['player_name']}"
    if season_current(row["season"], row["logged_at"]) is False:
        return "miss", f"stale season {row['season']}"
    team = _team_verdict(aliases, row["team"])
    if team == "missing":
        return "no_claim", ""
    if team == "mismatch":
        return "review", f"reported '{row['team']}', roster has {', '.join(aliases)}"
    return "hit", " / ".join(aliases)


def _save(conn, prediction_id, claim, actual, hit, source, *, replace: bool) -> None:
    verb = "INSERT OR REPLACE" if replace else "INSERT OR IGNORE"
    conn.execute(
        f"{verb} INTO results (prediction_id, claim, actual, hit, result_source, resolved_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (prediction_id, claim, actual, int(hit), source, datetime.now(UTC).isoformat()),
    )


def resolve_from_roster(conn: sqlite3.Connection, roster: dict) -> dict:
    aliases_by_name = {p["name"].lower(): p["team_aliases"] for p in roster["players"]}
    source = f"roster verified {roster.get('verified_as_of')}"
    outcome: dict = {"hit": 0, "miss": 0, "no_claim": 0, "review": []}
    with conn:
        for row in conn.execute(_UNRESOLVED, ("identity",)).fetchall():
            aliases = aliases_by_name.get(row["searched_name"].lower())
            if aliases is None:
                continue
            verdict, actual = identity_verdict(row, aliases)
            if verdict in ("hit", "miss"):
                _save(conn, row["id"], "identity", actual, verdict == "hit", source, replace=False)
                outcome[verdict] += 1
            elif verdict == "review":
                outcome["review"].append((row["id"], row["searched_name"], actual))
            else:
                outcome["no_claim"] += 1
    return outcome


def _parse_csv_row(conn, rec: dict) -> tuple[tuple | None, str | None]:
    """Return (record to save, None), (None, error), or (None, None) to skip."""
    actual = (rec.get("actual") or "").strip()
    hit_raw = (rec.get("hit") or "").strip().lower()
    if not actual and not hit_raw:
        return None, None
    pid = (rec.get("prediction_id") or "").strip()
    claim = (rec.get("claim") or "").strip().lower()
    if not pid.isdigit():
        return None, f"prediction_id '{pid}' is not a number"
    pred = conn.execute("SELECT * FROM predictions WHERE id = ?", (int(pid),)).fetchone()
    if pred is None:
        return None, f"no logged prediction with id {pid}"
    if claim not in CLAIMS:
        return None, f"claim '{claim}' must be one of {', '.join(CLAIMS)}"

    if hit_raw:
        if hit_raw not in ("1", "0", "hit", "miss"):
            return None, f"hit '{hit_raw}' must be 1, 0, hit, or miss"
        hit = hit_raw in ("1", "hit")
    elif claim == "draft":
        predicted, real = draft_tier(pred["draft_round"]), draft_tier(actual)
        if predicted is None:
            return None, f"predicted round '{pred['draft_round']}' is not a tier; set hit by hand"
        if real is None:
            return None, f"actual '{actual}' must be a pick 1-60, undrafted, or a tier"
        hit = predicted == real
    else:
        hit = (
            _name_ok(pred["searched_name"], pred["player_name"])
            and _team_verdict([actual], pred["team"]) == "match"
        )
    return (int(pid), claim, actual or None, hit), None


def apply_csv(conn: sqlite3.Connection, path: Path) -> tuple[int, list[str]]:
    with path.open(newline="") as f:
        records = list(csv.DictReader(f))
    parsed, errors = [], []
    for line_no, rec in enumerate(records, start=2):
        record, error = _parse_csv_row(conn, rec)
        if error:
            errors.append(f"line {line_no}: {error}")
        elif record:
            parsed.append(record)
    if errors:
        return 0, errors
    with conn:
        for pid, claim, actual, hit in parsed:
            _save(conn, pid, claim, actual, hit, f"csv {path.name}", replace=True)
    return len(parsed), []


def write_template(conn: sqlite3.Connection, path: Path) -> int:
    rows = []
    for pred in conn.execute(_UNRESOLVED, ("identity",)).fetchall():
        if pred["team"]:
            claimed = f"{pred['player_name']}, {pred['team']}, {pred['season'] or 'season unknown'}"
            rows.append((pred, "identity", claimed))
    for pred in conn.execute(_UNRESOLVED, ("draft",)).fetchall():
        if draft_tier(pred["draft_round"]):
            rows.append((pred, "draft", f"{pred['draft_year'] or 'year unknown'} {pred['draft_round']}"))
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["prediction_id", "claim", "player", "claimed", "confidence", "actual", "hit"])
        for pred, claim, claimed in rows:
            writer.writerow([pred["id"], claim, pred["searched_name"], claimed, pred["confidence"], "", ""])
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resolve logged report claims to hit or miss.")
    parser.add_argument("--csv", type=Path, help="apply hand-entered results from this CSV")
    parser.add_argument("--template", type=Path, help="write unresolved claims to this CSV")
    parser.add_argument("--roster", type=Path, default=EVALS_DIR / "roster.json")
    args = parser.parse_args(argv)

    conn = connect()
    try:
        if args.csv:
            applied, errors = apply_csv(conn, args.csv)
            if errors:
                print(f"{args.csv}: nothing written, fix these rows first:")
                for error in errors:
                    print(f"  {error}")
                return 1
            print(f"{args.csv}: {applied} results applied")

        roster = json.loads(args.roster.read_text())
        outcome = resolve_from_roster(conn, roster)
        print(
            f"identity from roster (verified {roster.get('verified_as_of')}): "
            f"{outcome['hit']} hit, {outcome['miss']} miss, "
            f"{outcome['no_claim']} with no team claimed"
        )
        if outcome["review"]:
            print("needs review, enter by hand via --template and --csv:")
            for pid, name, detail in outcome["review"]:
                print(f"  #{pid} {name}: {detail}")

        if args.template:
            print(f"{args.template}: {write_template(conn, args.template)} unresolved claims written")

        for claim, total, hits in conn.execute(
            "SELECT claim, COUNT(*), SUM(hit) FROM results GROUP BY claim ORDER BY claim"
        ):
            print(f"resolved {claim}: {total} ({hits} hit, {total - hits} miss)")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
