import hashlib
import hmac
import json
import logging
import os

import redis.asyncio as redis
from dotenv import load_dotenv
from redis.exceptions import RedisError

load_dotenv()

CACHE_TTL_SECONDS = 300   # 5 minutes

logger = logging.getLogger(__name__)


def cache_secret() -> bytes:
    secret = os.getenv("CACHE_SECRET")

    if not secret:
        raise RuntimeError("CACHE_SECRET is not set.")

    return secret.encode()


def make_key(query: str) -> str:
    """'  Python   Asyncio ' and 'python asyncio' share one key.

    The query is hashed, so Redis never stores the search text as a key.
    """
    normalized = " ".join(query.lower().split())
    digest = hmac.new(cache_secret(), normalized.encode(), hashlib.sha256).hexdigest()
    return f"search:{digest}"

def redis_url() -> str:
    url = os.getenv("REDIS_URL")

    if not url:
        raise RuntimeError("REDIS_URL is not set.")

    return url


class SearchCache:
    """Recent search results, kept in Redis.

    - Each entry expires CACHE_TTL_SECONDS after it was saved.
      Searching again does not extend that time, so results stay fresh.
    - When Redis is full, it removes the least recently used entries itself
      (the allkeys-lru setting), so there is no size limit in this code.
    """

    def __init__(self, client=None, ttl_seconds=CACHE_TTL_SECONDS):
        self._client = client          # tests pass a fake Redis
        self.ttl_seconds = ttl_seconds

        def client(self):
            if self._client is None:
                self._client = redis.from_url(
                    redis_url(),
                    decode_responses=True,
                    socket_connect_timeout=0.5,   # give up connecting after 0.5 s
                    socket_timeout=0.5,           # give up waiting for an answer after 0.5 s
                )
            return self._client

    async def get(self, query: str):
        """The saved response for this query, or None."""
        try:
            text = await self.client().get(make_key(query))
        except RedisError:
            logger.warning("status=cache_error action=get")
            return None              # Redis is down: act like a cache miss

        if text is None:
            return None

        return json.loads(text)

    async def has(self, query: str) -> bool:
        """Is a fresh response saved for this query? Changes nothing."""
        try:
            return await self.client().exists(make_key(query)) == 1
        except RedisError:
            logger.warning("status=cache_error action=has")
            return False

    async def set(self, query: str, value) -> None:
        """Save a response for ttl_seconds. Saving it again restarts the time."""
        try:
            await self.client().set(make_key(query), json.dumps(value), ex=self.ttl_seconds)
        except RedisError:
            logger.warning("status=cache_error action=set")