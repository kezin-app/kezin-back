"""The staff activity key against the stack's Redis (auth.md §2.5, story 13-4)."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from redis.asyncio import Redis

from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.modules.auth.infrastructure.redis.redis_staff_activity_store import (
    RedisStaffActivityStore,
    staff_activity_key,
)

pytestmark = pytest.mark.integration

T0 = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)

Scenario = Callable[[Redis, RedisStaffActivityStore], Awaitable[None]]


def _run(integration_settings: Any, scenario: Scenario) -> None:
    async def runner() -> None:
        redis = Redis.from_url(integration_settings.redis_url, decode_responses=False)
        try:
            await scenario(redis, RedisStaffActivityStore(redis))
        finally:
            await redis.aclose()

    asyncio.run(runner())


def test_record_and_get_round_trip_with_a_30_minute_lifetime(integration_settings: Any) -> None:
    session_id = uuid4()

    async def scenario(redis: Redis, store: RedisStaffActivityStore) -> None:
        assert await store.get(session_id) is None
        await store.record(session_id, at=T0)
        assert await store.get(session_id) == T0
        assert 0 < await redis.ttl(staff_activity_key(session_id)) <= 1800
        await redis.delete(staff_activity_key(session_id))

    _run(integration_settings, scenario)


def test_touch_moves_the_time_only_while_the_key_exists(integration_settings: Any) -> None:
    session_id = uuid4()

    async def scenario(redis: Redis, store: RedisStaffActivityStore) -> None:
        assert await store.touch(session_id, at=T0) is False
        assert await redis.exists(staff_activity_key(session_id)) == 0

        await store.record(session_id, at=T0)
        await redis.expire(staff_activity_key(session_id), 100)
        later = T0 + timedelta(minutes=7)
        assert await store.touch(session_id, at=later) is True
        assert await store.get(session_id) == later
        assert await redis.ttl(staff_activity_key(session_id)) > 1000
        await redis.delete(staff_activity_key(session_id))

    _run(integration_settings, scenario)


@pytest.mark.parametrize("stored", [b"not-a-time", b"2026-11-30T09:00:00", b"\xff\xfe"])
def test_an_unreadable_entry_is_a_failure_not_a_miss(
    integration_settings: Any, stored: bytes
) -> None:
    session_id = uuid4()

    async def scenario(redis: Redis, store: RedisStaffActivityStore) -> None:
        await redis.set(staff_activity_key(session_id), stored, ex=60)
        try:
            with pytest.raises(InvalidDependencyStateError):
                await store.get(session_id)
        finally:
            await redis.delete(staff_activity_key(session_id))

    _run(integration_settings, scenario)


def test_a_redis_error_is_dependency_unavailable() -> None:
    async def scenario() -> None:
        redis = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
        store = RedisStaffActivityStore(redis)
        try:
            with pytest.raises(DependencyUnavailableError):
                await store.get(uuid4())
            with pytest.raises(DependencyUnavailableError):
                await store.touch(uuid4(), at=T0)
        finally:
            await redis.aclose()

    asyncio.run(scenario())
