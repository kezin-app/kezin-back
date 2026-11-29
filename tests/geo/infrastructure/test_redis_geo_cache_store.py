import asyncio

import pytest
from redis.asyncio import Redis

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.geocoding import GeocodingMatch, GeocodingMatchKind
from app.modules.geo.domain.interfaces.stores import ReverseCacheEntry
from app.modules.geo.infrastructure.redis.redis_geo_cache_store import RedisGeoCacheStore


def test_a_redis_failure_is_a_dependency_failure_not_a_miss() -> None:
    async def scenario() -> None:
        # Nothing listens on port 1: the connection is refused at once.
        redis = Redis.from_url("redis://127.0.0.1:1/0", decode_responses=False)
        store = RedisGeoCacheStore(redis)
        try:
            with pytest.raises(DependencyUnavailableError):
                await store.get_search("geo:search:x")
            with pytest.raises(DependencyUnavailableError):
                await store.put_search(
                    "geo:search:x",
                    [GeocodingMatch("L", GeocodingMatchKind.POI, "Address", 1.0, 2.0)],
                    60,
                )
        finally:
            await redis.aclose()

    asyncio.run(scenario())


def test_a_redis_failure_on_a_reverse_entry_is_a_dependency_failure() -> None:
    async def scenario() -> None:
        redis = Redis.from_url("redis://127.0.0.1:1/0", decode_responses=False)
        store = RedisGeoCacheStore(redis)
        try:
            with pytest.raises(DependencyUnavailableError):
                await store.get_reverse("geo:reverse:x")
            with pytest.raises(DependencyUnavailableError):
                await store.put_reverse("geo:reverse:x", ReverseCacheEntry("Address"), 60)
        finally:
            await redis.aclose()

    asyncio.run(scenario())
