import asyncio
import logging

import fakeredis
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.services.cache import SearchCache, make_key


def new_cache():
    """A cache backed by a fake Redis kept in memory: no server needed."""
    fake_redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    return SearchCache(client=fake_redis), fake_redis


def run(coroutine):
    return asyncio.run(coroutine)


# ---------- saving and reading ----------

def test_saved_response_can_be_read_back():
    cache, _ = new_cache()

    async def steps():
        await cache.set("python asyncio", {"results": ["a"]})
        return await cache.get("python asyncio")

    assert run(steps()) == {"results": ["a"]}


def test_query_never_saved_is_a_miss():
    cache, _ = new_cache()

    assert run(cache.get("never searched")) is None


def test_case_and_extra_spaces_share_one_entry():
    cache, _ = new_cache()

    async def steps():
        await cache.set("Python Asyncio", {"results": ["a"]})
        return await cache.get("  python   asyncio ")

    assert run(steps()) == {"results": ["a"]}


def test_different_query_is_a_miss():
    cache, _ = new_cache()

    async def steps():
        await cache.set("python", {"results": ["snake"]})
        return await cache.get("python asyncio")

    assert run(steps()) is None


def test_has_tells_whether_a_response_is_saved():
    cache, _ = new_cache()

    async def steps():
        await cache.set("python", {"results": ["a"]})
        return await cache.has("Python"), await cache.has("rust")

    assert run(steps()) == (True, False)


# ---------- the key ----------

def test_key_is_a_hash_not_the_search_text():
    key = make_key("my private search")

    assert key.startswith("search:")
    assert len(key) == len("search:") + 64          # a full SHA-256 hex digest
    assert "private" not in key


def test_redis_never_stores_the_search_text_as_a_key():
    cache, fake_redis = new_cache()

    async def steps():
        await cache.set("my private search", {"results": []})
        return await fake_redis.keys("*")

    keys = run(steps())

    assert keys == [make_key("my private search")]
    assert all("private" not in key for key in keys)


def test_a_different_secret_gives_a_different_key(monkeypatch):
    first = make_key("python")
    monkeypatch.setenv("CACHE_SECRET", "another-secret")

    assert make_key("python") != first


# ---------- expiry ----------

def test_entry_expires_after_ttl_seconds():
    cache, fake_redis = new_cache()

    async def steps():
        await cache.set("python", {"results": ["a"]})
        return await fake_redis.ttl(make_key("python"))

    assert run(steps()) == 300


def test_reading_an_entry_does_not_extend_its_time():
    cache, fake_redis = new_cache()
    key = make_key("python")

    async def steps():
        await cache.set("python", {"results": ["a"]})
        await fake_redis.expire(key, 10)          # pretend 290 seconds have passed
        await cache.get("python")                 # a re-search
        return await fake_redis.ttl(key)

    assert run(steps()) == 10


def test_saving_again_restarts_the_time_with_the_new_response():
    cache, fake_redis = new_cache()
    key = make_key("python")

    async def steps():
        await cache.set("python", {"results": ["old"]})
        await fake_redis.expire(key, 10)
        await cache.set("python", {"results": ["new"]})
        return await fake_redis.ttl(key), await cache.get("python")

    assert run(steps()) == (300, {"results": ["new"]})


def test_expired_entry_is_a_miss():
    cache, fake_redis = new_cache()

    async def steps():
        await cache.set("python", {"results": ["a"]})
        await fake_redis.delete(make_key("python"))   # what Redis does at expiry
        return await cache.get("python"), await cache.has("python")

    assert run(steps()) == (None, False)


# ---------- when Redis is down ----------

class BrokenRedis:
    """A Redis that cannot be reached."""

    async def get(self, key):
        raise RedisConnectionError("down")

    async def exists(self, key):
        raise RedisConnectionError("down")

    async def set(self, key, value, ex=None):
        raise RedisConnectionError("down")


def test_redis_down_acts_like_an_empty_cache_and_never_crashes():
    cache = SearchCache(client=BrokenRedis())

    async def steps():
        await cache.set("python", {"results": ["a"]})     # must not raise
        return await cache.get("python"), await cache.has("python")

    assert run(steps()) == (None, False)


def test_redis_errors_are_logged_without_the_search(caplog):
    cache = SearchCache(client=BrokenRedis())

    with caplog.at_level(logging.WARNING):
        run(cache.get("my private search"))

    assert "status=cache_error" in caplog.text
    assert "private" not in caplog.text


# ---------- missing settings ----------

def test_missing_secret_is_an_error_not_a_silent_miss(monkeypatch):
    cache, _ = new_cache()
    monkeypatch.delenv("CACHE_SECRET")

    with pytest.raises(RuntimeError, match="CACHE_SECRET"):
        run(cache.get("python"))


def test_missing_redis_url_is_an_error(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)

    with pytest.raises(RuntimeError, match="REDIS_URL"):
        SearchCache().client()
