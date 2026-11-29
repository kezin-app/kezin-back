"""The geo cache store against the stack's Redis."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from redis.asyncio import Redis

from app.common.integrations.geocoding import GeocodingMatch, GeocodingMatchKind
from app.modules.geo.domain.interfaces.stores import ReverseCacheEntry
from app.modules.geo.infrastructure.redis.redis_geo_cache_store import RedisGeoCacheStore

pytestmark = pytest.mark.integration

KEY = "geo:search:synthetic"
MATCHES = [
    GeocodingMatch(
        "Республика алаңы", GeocodingMatchKind.POI, "Республика алаңы, Алматы", 43.2, 76.9
    ),
    GeocodingMatch("Abay 44", GeocodingMatchKind.ADDRESS, "44 Abay Avenue, Almaty", 43.24, 76.93),
]


def _run(integration_settings: Any, scenario: Callable[[Redis], Awaitable[None]]) -> None:
    async def runner() -> None:
        redis = Redis.from_url(integration_settings.redis_url, decode_responses=False)
        try:
            await redis.flushdb()
            await scenario(redis)
        finally:
            await redis.flushdb()
            await redis.aclose()

    asyncio.run(runner())


def test_matches_round_trip_with_their_ttl(integration_settings: Any) -> None:
    async def scenario(redis: Redis) -> None:
        store = RedisGeoCacheStore(redis)

        await store.put_search(KEY, MATCHES, 86400)

        assert await store.get_search(KEY) == MATCHES
        assert 86000 < await redis.ttl(KEY) <= 86400

    _run(integration_settings, scenario)


def test_an_empty_answer_is_cached_as_an_empty_list(integration_settings: Any) -> None:
    async def scenario(redis: Redis) -> None:
        store = RedisGeoCacheStore(redis)

        await store.put_search(KEY, [], 60)

        assert await store.get_search(KEY) == []

    _run(integration_settings, scenario)


def test_a_missing_key_is_a_miss(integration_settings: Any) -> None:
    async def scenario(redis: Redis) -> None:
        assert await RedisGeoCacheStore(redis).get_search(KEY) is None

    _run(integration_settings, scenario)


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b'{"a": 1}',
        b'[{"label": "x"}]',
        b'[{"label":"x","kind":"zzz","address_text":"abc","lat":1,"lng":2}]',
    ],
)
def test_an_unreadable_value_is_a_miss(integration_settings: Any, raw: bytes) -> None:
    async def scenario(redis: Redis) -> None:
        await redis.set(KEY, raw)

        assert await RedisGeoCacheStore(redis).get_search(KEY) is None

    _run(integration_settings, scenario)


REVERSE_KEY = "geo:reverse:43.23810:76.94520:en"


def test_a_reverse_address_round_trips_with_its_ttl(integration_settings: Any) -> None:
    async def scenario(redis: Redis) -> None:
        store = RedisGeoCacheStore(redis)

        await store.put_reverse(REVERSE_KEY, ReverseCacheEntry("Республика алаңы, Алматы"), 86400)

        assert await store.get_reverse(REVERSE_KEY) == ReverseCacheEntry("Республика алаңы, Алматы")
        assert 86000 < await redis.ttl(REVERSE_KEY) <= 86400

    _run(integration_settings, scenario)


def test_no_address_is_stored_as_the_none_marker_and_read_back_as_none(
    integration_settings: Any,
) -> None:
    async def scenario(redis: Redis) -> None:
        store = RedisGeoCacheStore(redis)

        await store.put_reverse(REVERSE_KEY, ReverseCacheEntry(None), 60)

        assert await redis.get(REVERSE_KEY) == b"none"
        assert await store.get_reverse(REVERSE_KEY) == ReverseCacheEntry(None)

    _run(integration_settings, scenario)


def test_an_address_spelled_none_is_not_the_marker(integration_settings: Any) -> None:
    async def scenario(redis: Redis) -> None:
        store = RedisGeoCacheStore(redis)

        await store.put_reverse(REVERSE_KEY, ReverseCacheEntry("none"), 60)

        assert await store.get_reverse(REVERSE_KEY) == ReverseCacheEntry("none")

    _run(integration_settings, scenario)


def test_a_missing_reverse_key_is_a_miss(integration_settings: Any) -> None:
    async def scenario(redis: Redis) -> None:
        assert await RedisGeoCacheStore(redis).get_reverse(REVERSE_KEY) is None

    _run(integration_settings, scenario)


@pytest.mark.parametrize("raw", [b"not json", b"12", b'["x"]', b"{}"])
def test_an_unreadable_reverse_value_is_a_miss(integration_settings: Any, raw: bytes) -> None:
    async def scenario(redis: Redis) -> None:
        await redis.set(REVERSE_KEY, raw)

        assert await RedisGeoCacheStore(redis).get_reverse(REVERSE_KEY) is None

    _run(integration_settings, scenario)
