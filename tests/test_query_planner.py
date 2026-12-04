import pytest

from app.services.query_planner import plan_sources
from app.sources.base import SearchSource


def fake(source_name):
    class Fake(SearchSource):
        name = source_name

        async def search(self, query, client):
            return []

    return Fake()


ALL = [fake("tavily"), fake("wikipedia"), fake("stackoverflow")]


def planned(query, sources=ALL):
    return [source.name for source in plan_sources(query, sources)]


@pytest.mark.parametrize(
    "query, expected",
    [
        # general searches: no Stack Overflow
        ("history of bangladesh", ["tavily", "wikipedia"]),
        ("best laptops 2026", ["tavily", "wikipedia"]),
        ("who was rabindranath tagore", ["tavily", "wikipedia"]),
        # everyday words that are also programming words: still general
        ("list of countries in asia", ["tavily", "wikipedia"]),
        ("class 10 exam result", ["tavily", "wikipedia"]),
        ("medical error statistics", ["tavily", "wikipedia"]),
        ("java island volcano", ["tavily", "wikipedia"]),
        ("taylor swift songs", ["tavily", "wikipedia"]),
        # programming searches: no Wikipedia
        ("python asyncio timeout error", ["tavily", "stackoverflow"]),
        ("fastapi dependency injection", ["tavily", "stackoverflow"]),
        ("how to reverse a string in java", ["tavily", "stackoverflow"]),
        ("rust borrow checker error", ["tavily", "stackoverflow"]),
        ("git push rejected", ["tavily", "stackoverflow"]),
        ("TypeError: undefined is not a function", ["tavily", "stackoverflow"]),
        ("df.groupby() returns nan", ["tavily", "stackoverflow"]),
        ("read_csv encoding error", ["tavily", "stackoverflow"]),
        ("react useEffect runs twice", ["tavily", "stackoverflow"]),
        ("error 404 not found nginx", ["tavily", "stackoverflow"]),
        # programming definitions: all three
        ("what is docker", ["tavily", "wikipedia", "stackoverflow"]),
        ("what is a python decorator", ["tavily", "wikipedia", "stackoverflow"]),
        # one word is too ambiguous: all three
        ("python", ["tavily", "wikipedia", "stackoverflow"]),
        ("java", ["tavily", "wikipedia", "stackoverflow"]),
    ],
)
def test_each_search_goes_to_the_sources_likely_to_help(query, expected):
    assert planned(query) == expected


def test_tavily_is_always_asked():
    for query in ["history of bangladesh", "python asyncio error", "what is docker"]:
        assert "tavily" in planned(query)


def test_matching_ignores_case():
    assert planned("PYTHON ASYNCIO") == planned("python asyncio")


def test_words_inside_other_words_do_not_count():
    # "class" is a programming word, but "classical" is not.
    assert planned("classical music history") == ["tavily", "wikipedia"]


def test_sources_it_does_not_know_are_always_kept():
    others = [fake("tavily"), fake("brave")]

    assert planned("history of bangladesh", others) == ["tavily", "brave"]


def test_never_sends_a_search_nowhere():
    only_wikipedia = [fake("wikipedia")]

    assert planned("python asyncio error", only_wikipedia) == ["wikipedia"]
