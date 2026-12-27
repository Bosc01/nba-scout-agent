"""The messages for a name that cannot be searched. Visitors see them as they are."""

import pytest
from fastapi import HTTPException

import main


@pytest.mark.parametrize("name", ["Shaquille O'Neal", "Karl-Anthony Towns", "Jaren Jackson Jr.", "Nikola Jokić"])
def test_real_names_pass(name):
    assert main._clean_player_name(f"  {name} ") == name


@pytest.mark.parametrize("school", ["Texas A&M", "St. John's"])
def test_a_school_may_have_an_ampersand(school):
    assert main._clean_player_name(school, main.TEAM_FIELD) == school


@pytest.mark.parametrize(
    ("name", "words"),
    [("", "Type a player name."), ("x" * 81, "at most 80 characters"), ("<<>>", "letters, periods, hyphens")],
)
def test_a_refused_name_says_what_to_do(name, words):
    with pytest.raises(HTTPException) as refused:
        main._clean_player_name(name)
    assert refused.value.status_code == 400
    assert words in refused.value.detail
    assert "_" not in refused.value.detail


def test_a_player_name_with_an_ampersand_is_refused():
    with pytest.raises(HTTPException):
        main._clean_player_name("A & B")
