import os
from html.parser import HTMLParser
from urllib.parse import quote

import httpx
from dotenv import load_dotenv

from app.models import SearchResult
from app.services.snippets import clean_snippet
from app.sources.base import SearchSource

load_dotenv()

API_URL = "https://en.wikipedia.org/w/api.php"
ARTICLE_URL = "https://en.wikipedia.org/wiki/"
MAX_RESULTS = 5


def user_agent() -> str:
    """Wikimedia's User-Agent policy asks every app to say how to contact its
    operator; requests without one are refused (HTTP 403). The address comes
    from the environment, so it is never written in the code."""
    contact = os.getenv("CONTACT_EMAIL")

    if not contact:
        raise RuntimeError("CONTACT_EMAIL is not set.")

    return f"PrivateSearch/0.1 ({contact})"


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def remove_html(value: str) -> str:
    """Keep only the text of an HTML fragment (also decodes &amp; etc.)."""
    parser = TextExtractor()
    parser.feed(value)
    parser.close()
    return "".join(parser.parts)


class WikipediaSource(SearchSource):
    name = "wikipedia"

    async def search(self, query: str, client: httpx.AsyncClient) -> list[SearchResult]:
        response = await client.get(
            API_URL,
            headers={"User-Agent": user_agent()},
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": MAX_RESULTS,
                "srprop": "snippet",
                "format": "json",
            },
        )

        if response.status_code != 200:
            raise RuntimeError(f"Wikipedia search failed: HTTP {response.status_code}")

        data = response.json()

        if "error" in data:
            raise RuntimeError("Wikipedia returned an API error.")

        return self.parse(data)

    def parse(self, data: dict) -> list[SearchResult]:
        items = []

        for item in data.get("query", {}).get("search", []):
            if not isinstance(item, dict) or not isinstance(item.get("title"), str):
                continue

            title = item["title"]
            page = quote(title.replace(" ", "_"), safe="")
            snippet = item.get("snippet")

            items.append({
                "title": title,
                "url": ARTICLE_URL + page,
                "snippet": clean_snippet(remove_html(snippet)) if isinstance(snippet, str) else "",
            })

        return self.build_results(items)
