"""Append-only SQLite log with one row per freshly generated report.

The row is the prediction as it was made: what was asked, what the agent
claimed, how confident it was, which model and prompt produced it, and how
old each piece of source data was. Results are filled in later by
evals/resolve.py, never here.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "predictions.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    logged_at TEXT NOT NULL,
    searched_name TEXT NOT NULL,
    team_context TEXT,
    player_name TEXT,
    team TEXT,
    season TEXT,
    draft_year INTEGER,
    draft_round TEXT,
    confidence REAL NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    code_version TEXT,
    source_fetches_json TEXT NOT NULL,
    validation_issues_json TEXT NOT NULL,
    report_json TEXT NOT NULL
);

-- One row per scored claim. No row means unresolved, never a miss.
CREATE TABLE IF NOT EXISTS results (
    prediction_id INTEGER NOT NULL REFERENCES predictions(id),
    claim TEXT NOT NULL CHECK (claim IN ('identity', 'draft')),
    actual TEXT,
    hit INTEGER NOT NULL CHECK (hit IN (0, 1)),
    result_source TEXT NOT NULL,
    resolved_at TEXT NOT NULL,
    PRIMARY KEY (prediction_id, claim)
);
"""


def db_path() -> str:
    return os.getenv("PREDICTION_LOG_PATH") or str(_DEFAULT_PATH)


def connect() -> sqlite3.Connection:
    path = db_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def log_report(
    report: dict[str, Any],
    *,
    searched_name: str,
    team_context: str | None,
    model: str,
    prompt_version: str,
    source_fetches: list[dict[str, Any]],
    validation_issues: list[str],
) -> int | None:
    """Insert one row. Returns the row id, or None if the write failed.

    A failed write must not cost the user their report, but it is printed
    so a missing row is never silent.
    """
    draft = report.get("draft_projection") or {}
    row = (
        datetime.now(UTC).isoformat(),
        searched_name,
        team_context,
        report.get("player_name"),
        report.get("team"),
        report.get("season"),
        draft.get("year"),
        draft.get("round"),
        report.get("confidence"),
        model,
        prompt_version,
        os.getenv("RAILWAY_GIT_COMMIT_SHA"),
        json.dumps(source_fetches),
        json.dumps(validation_issues),
        json.dumps(report),
    )
    try:
        conn = connect()
        try:
            with conn:
                cursor = conn.execute(
                    "INSERT INTO predictions (logged_at, searched_name, team_context, player_name,"
                    " team, season, draft_year, draft_round, confidence, model, prompt_version,"
                    " code_version, source_fetches_json, validation_issues_json, report_json)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    row,
                )
            return cursor.lastrowid
        finally:
            conn.close()
    except Exception as exc:
        print(f"Warning: prediction log write failed for '{searched_name}': {exc}")
        return None
