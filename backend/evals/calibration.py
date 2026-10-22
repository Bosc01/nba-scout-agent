"""Calibration report: does stated confidence match how often reports are right?

For each claim type (identity, draft), resolved claims are bucketed by the
report's stated confidence. Each bucket shows the number of claims, the
actual hit rate, the mean stated confidence, and the gap between them
(stated minus actual: positive means overconfident). Reports under 50%
confidence get their own row rather than being dropped.

The Brier score is the mean squared distance between stated confidence and
the outcome (1 hit, 0 miss). Lower is better. It is printed next to the
score of always predicting the overall hit rate, which is the bar a useful
confidence number has to beat.

Usage (from backend/):

    python -m evals.calibration
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.prediction_log import connect  # noqa: E402

BUCKETS = (("under 50", 0, 50), ("50-59", 50, 60), ("60-69", 60, 70), ("70-79", 70, 80), ("80+", 80, 101))
SMALL_SAMPLE = 20


def bucket_label(confidence: float) -> str:
    pct = int(round(confidence * 100, 6))
    return next(label for label, low, high in BUCKETS if low <= pct < high)


def calibration(pairs: list[tuple[float, int]]) -> dict:
    """pairs are (stated confidence 0-1, hit 0 or 1)."""
    buckets = []
    for label, _, _ in BUCKETS:
        members = [(c, h) for c, h in pairs if bucket_label(c) == label]
        if not members:
            buckets.append({"label": label, "n": 0})
            continue
        hit_rate = sum(h for _, h in members) / len(members)
        stated = sum(c for c, _ in members) / len(members)
        buckets.append({"label": label, "n": len(members), "hit_rate": hit_rate,
                        "stated": stated, "gap": stated - hit_rate})
    n = len(pairs)
    hits = sum(h for _, h in pairs)
    base = hits / n if n else None
    return {
        "buckets": buckets,
        "n": n,
        "hits": hits,
        "hit_rate": base,
        "brier": sum((c - h) ** 2 for c, h in pairs) / n if n else None,
        "brier_base_rate": base * (1 - base) if n else None,
    }


def format_report(claim: str, result: dict) -> str:
    if not result["n"]:
        return f"{claim}: no resolved claims yet. Run python -m evals.resolve first."
    lines = [
        f"{claim}: {result['n']} resolved claims",
        f"  {'confidence':<11}{'claims':>7}{'hit rate':>10}{'stated':>9}{'gap':>8}",
    ]
    for b in result["buckets"]:
        if not b["n"]:
            lines.append(f"  {b['label']:<11}{0:>7}{'--':>10}{'--':>9}{'--':>8}")
            continue
        flag = "  (too few to judge)" if b["n"] < SMALL_SAMPLE else ""
        lines.append(
            f"  {b['label']:<11}{b['n']:>7}{b['hit_rate']:>10.1%}{b['stated']:>9.1%}"
            f"{b['gap'] * 100:>+8.1f}{flag}"
        )
    lines.append(
        f"  overall hit rate {result['hit_rate']:.1%} ({result['hits']} of {result['n']})"
    )
    lines.append(
        f"  Brier score {result['brier']:.3f} (lower is better; always predicting "
        f"{result['hit_rate']:.1%} would score {result['brier_base_rate']:.3f})"
    )
    return "\n".join(lines)


def main() -> int:
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT r.claim, p.confidence, r.hit FROM results r"
            " JOIN predictions p ON p.id = r.prediction_id"
        ).fetchall()
    finally:
        conn.close()
    print("gap = stated minus actual, in points; positive means overconfident\n")
    for claim in ("identity", "draft"):
        pairs = [(row["confidence"], row["hit"]) for row in rows if row["claim"] == claim]
        print(format_report(claim, calibration(pairs)))
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
