"""Checks that every number in a report's sentences came from a tool.

The model writes the strengths, weaknesses, and other sentences freely. This
finds the numbers in them that no tool returned, so that a made-up statistic
shows up in the scorecard. It cannot tell whether a real number is attached to
the wrong thing, and it skips single digits such as the 3 in "3 seasons".
"""

import re
from decimal import ROUND_HALF_UP, Decimal

# Seasons (2025-26) and heights (6-10) are compared whole.
_PAIR = re.compile(r"(?<![\w.])(?:\d{4}-\d{2}(?![\d-])|[5-8]-\d{1,2}(?:\.\d+)?(?![\w%-]))")
# Years are left out, because "the 2026 draft" is not a statistic.
_NUMBER = re.compile(r"(?<![\w.,])(?!(?:19|20)\d\d\b)(?:\d+\.\d+|\d{2,}|\.\d+)")
# Fields that hold digits but no facts about the player.
_NOT_FACTS = {"fetched_at", "source_url", "url", "http_status", "confidence", "error", "birth_date"}


def _sentences(report: dict) -> list[str]:
    comp, draft = report.get("nba_comp") or {}, report.get("draft_projection") or {}
    texts = [
        *(report.get("strengths") or []),
        *(report.get("weaknesses") or []),
        comp.get("reasoning"),
        draft.get("notes"),
        report.get("confidence_notes"),
    ]
    return [t for t in texts if t]


def _facts(node) -> list[str]:
    """Every value that the tools returned, as text."""
    if isinstance(node, dict):
        return [t for k, v in node.items() if k not in _NOT_FACTS for t in _facts(v)]
    if isinstance(node, list):
        return [t for v in node for t in _facts(v)]
    return [] if node is None else [str(node)]


def _is_known(number: str, known: set[Decimal]) -> bool:
    """True when a known value rounds to the number as it is written."""
    wanted = Decimal(number)
    step = Decimal(1).scaleb(wanted.as_tuple().exponent)
    return any(v.quantize(step, ROUND_HALF_UP) == wanted for v in known)


def check_numbers(report: dict, tool_results: list) -> tuple[int, list[str]]:
    """Return how many numbers were checked, and the ones that no tool returned."""
    facts = " ".join([*_facts(tool_results), str(report.get("age") or "")])
    pairs = set(_PAIR.findall(facts))
    values = {Decimal(n) for n in re.findall(r"\d+\.\d+|\d+|\.\d+", _PAIR.sub(" ", facts))}
    # 0.489 on a page is 48.9% in a sentence.
    known = values | {v * 100 for v in values if v <= 1}

    checked, unknown = 0, []
    for text in _sentences(report):
        numbers = _NUMBER.findall(_PAIR.sub(" ", text))
        found = _PAIR.findall(text)
        checked += len(numbers) + len(found)
        unknown += [f"{p}: {text}" for p in found if p not in pairs]
        unknown += [f"{n}: {text}" for n in numbers if not _is_known(n, known)]
    return checked, unknown
