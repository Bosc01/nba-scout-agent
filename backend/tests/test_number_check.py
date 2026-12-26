import pytest

from evals.number_check import check_numbers

# Values from a real Cooper Flagg report on 2026-12-26.
TOOLS = [
    {
        "season": "2026-27", "height": "6-9", "pts": 27.1, "fg_pct": 0.489, "ast": 7.9, "fta": 8.8,
        "ft_pct": 0.873, "games": 28, "fetched_at": "2026-12-26T06:31:44.555555+00:00",
        "earlier_seasons": [{"season": "2025-26", "pts": 21.0, "ast": 4.5, "games": 70}],
    },
    [{"title": "Flagg", "url": "https://example.com/99", "snippet": "He shot 38.5% from three at Duke."}],
]


@pytest.mark.parametrize(
    ("sentence", "checked"),
    [
        ("Averaging 27.1 points on 48.9% shooting across 28 games this season.", 3),
        ("Playmaking jumped to 7.9 assists a game, up from 4.5 in 2025-26.", 3),
        ("At 6-9 he makes 87% of his free throws.", 2),
        ("He hit 38.5% from three at Duke, and 3 of his 4 seasons are ahead of him.", 1),
        ("A lottery pick in the 2025 draft.", 0),
    ],
)
def test_numbers_that_the_tools_returned(sentence, checked):
    assert check_numbers({"strengths": [sentence]}, TOOLS) == (checked, [])


@pytest.mark.parametrize(
    "made_up",
    ["12.4", "41.2%", "2024-25", "6-11", "99", "55", "6.1"],
    # 6.1 is the difference between two seasons. 99 and 55 are only in a link and a time.
)
def test_numbers_that_no_tool_returned(made_up):
    checked, unknown = check_numbers({"weaknesses": [f"The number is {made_up} here."]}, TOOLS)
    assert checked == 1
    assert len(unknown) == 1


def test_every_written_part_is_read():
    report = {
        "strengths": ["77.7"], "weaknesses": ["77.7"], "confidence_notes": "77.7",
        "nba_comp": {"name": "X", "reasoning": "77.7"}, "draft_projection": {"notes": "77.7"},
    }
    assert len(check_numbers(report, TOOLS)[1]) == 5
