import pytest
from ddgs.exceptions import DDGSException

from tools import search as search_module
from tools.bbref import _agreed_wingspan, get_wingspan


def _hit(title, href, body=""):
    return {"title": title, "href": href, "body": body}


class _Engines:
    """Stands in for the search package."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def __call__(self, timeout):
        return self

    def text(self, query, backend, max_results):
        self.asked.append(backend)
        if backend not in self.answers:
            raise DDGSException("No results found.")
        return self.answers[backend]


@pytest.fixture
def no_html_fallback(monkeypatch):
    async def nothing(query, max_results):
        return []

    monkeypatch.setattr(search_module, "_html_fallback_search", nothing)


# Sites that a search for these players really returned on 2026-12-26.
JUNK = [
    _hit("Victor Insurance", "https://www.victorinsurance.com/"),
    _hit("Victor - Wikipedia", "https://en.wikipedia.org/wiki/Victor"),
]
REAL = _hit("NBA Draft Scouting Report: France's Victor Wembanyama", "https://www.si.com/nba/draft/x", "He stands at 7-foot-4.")


@pytest.mark.asyncio
async def test_only_trusted_pages_about_the_player_are_kept(monkeypatch, no_html_fallback):
    unknown = _hit("Victor Wembanyama skill grades", "https://www.simulnba.com/x", "Victor Wembanyama: 99th percentile")
    monkeypatch.setattr(search_module, "DDGS", _Engines({"yahoo": [*JUNK, unknown, REAL]}))
    found = await search_module.search("Victor Wembanyama scouting report", about="Victor Wembanyama")
    assert [r["url"] for r in found] == [REAL["href"]]


@pytest.mark.asyncio
async def test_the_second_engine_is_asked_when_the_first_has_nothing_useful(monkeypatch, no_html_fallback):
    broken = _hit("Victor Wembanyama", "/go/v1/AfcEKY1GFX18")
    engines = _Engines({"yahoo": JUNK, search_module._ENGINES[1]: [broken, REAL]})
    monkeypatch.setattr(search_module, "DDGS", engines)
    found = await search_module.search("q", about="Victor Wembanyama")
    assert engines.asked == list(search_module._ENGINES)
    assert [r["url"] for r in found] == [REAL["href"]]


@pytest.mark.asyncio
async def test_no_results_is_not_an_error(monkeypatch, no_html_fallback):
    monkeypatch.setattr(search_module, "DDGS", _Engines({}))
    assert await search_module.search("q", about="Kam Jones") == []


# Sentences from real results on 2026-12-26.
HOOPSMATIC = {
    "url": "https://hoopsmatic.com/prospect-database?player=jalen-williams",
    "snippet": "Jalen Williams measured 6'4.5\" without shoes, with a 7'2.25\" wingspan, an 8'9.5\" standing reach.",
}
NBADRAFT = {
    "url": "https://www.nbadraft.net/2022-nba-draft-combine-measurements-winners-and-losers/",
    "snippet": "Winners: Jalen Williams, Santa Clara The wing came in at 6\u20194.5 barefoot but his 7\u20192 wingspan was the longest.",
}
MARK_WILLIAMS = {
    "url": "https://www.sbnation.com/nba/2022/5/20/23131963/nba-draft-combine-2022-winners-losers",
    "snippet": "Jalen Williams rose. The Duke center is huge: Williams measured at 7\u20192 in shoes with a 7\u20196.5 wingspan.",
}


def test_the_wingspan_of_another_williams_is_not_used():
    assert _agreed_wingspan("Jalen Williams", [MARK_WILLIAMS]) is None
    assert _agreed_wingspan("Jalen Williams", [MARK_WILLIAMS, HOOPSMATIC, NBADRAFT]) == ("7-2.25", HOOPSMATIC["url"])


def test_pages_that_disagree_give_no_wingspan():
    other = {"url": "https://example.com/jalen-williams", "snippet": "A 6'9\" wingspan."}
    assert _agreed_wingspan("Jalen Williams", [HOOPSMATIC, other]) is None
    assert _agreed_wingspan("Jalen Williams", [other, HOOPSMATIC, NBADRAFT])[0] == "7-2.25"


@pytest.mark.asyncio
async def test_wingspan_not_found(monkeypatch, no_html_fallback):
    monkeypatch.setattr(search_module, "DDGS", _Engines({"yahoo": JUNK}))
    assert (await get_wingspan("Victor Wembanyama"))["status"] == "not_found"
