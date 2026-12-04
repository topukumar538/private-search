import asyncio

import fakeredis
import httpx
import pytest

from app import main as main_module
from app.services import search as search_module
from app.services.cache import SearchCache
from app.services.rate_limiter import RateLimiter


class FakeNetwork:
    """Stands in for the internet: records requests, returns a set response."""

    def __init__(self):
        self.requests = []
        self.status = 200
        self.payload = {}
        self.text = None

    def respond(self, payload=None, status=200, text=None):
        self.payload = payload if payload is not None else {}
        self.status = status
        self.text = text

    def _handle(self, request):
        self.requests.append(request)

        if self.text is not None:
            return httpx.Response(self.status, text=self.text)

        return httpx.Response(self.status, json=self.payload)

    def search(self, source, query="python"):
        async def run():
            transport = httpx.MockTransport(self._handle)
            async with httpx.AsyncClient(transport=transport) as client:
                return await source.search(query, client)

        return asyncio.run(run())


@pytest.fixture
def network():
    return FakeNetwork()


@pytest.fixture(autouse=True)
def contact_email(monkeypatch):
    """Every test runs with a fake operator contact, never the real one."""
    monkeypatch.setenv("CONTACT_EMAIL", "test@example.com")


@pytest.fixture(autouse=True)
def cache_secret(monkeypatch):
    """Every test hashes cache keys with a fake secret, never the real one."""
    monkeypatch.setenv("CACHE_SECRET", "test-secret")


@pytest.fixture(autouse=True)
def empty_cache(monkeypatch):
    """Every test starts with an empty cache and closed circuit breakers,
    so tests never share results or failures.

    The cache uses a fake Redis kept in memory, so tests need no Redis server."""
    fake_redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    monkeypatch.setattr(search_module, "cache", SearchCache(client=fake_redis))
    monkeypatch.setattr(search_module, "breakers", {})


@pytest.fixture(autouse=True)
def fresh_rate_limiter(monkeypatch):
    """Every test starts with nobody rate-limited."""
    monkeypatch.setattr(main_module, "rate_limiter", RateLimiter())
