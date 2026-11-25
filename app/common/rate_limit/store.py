"""Rolling-window request counters in Redis.

Each counter is a sorted set of request markers scored by their time in milliseconds. One Lua
script checks every counter of a request and records the request in all of them only when none
is full, so concurrent requests can never pass a limit together. A refused request is not
recorded: the window holds exactly the accepted requests, and `retry_at` is the moment the
oldest of them leaves the window of the fullest counter.

The time comes from the caller's clock, not from Redis, so every instance of the API and the
tests agree on one notion of now.
"""

from collections.abc import Awaitable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Protocol, cast
from uuid import uuid4

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError

_DEPENDENCY = "redis"

# KEYS: the counters. ARGV: now (ms), window (ms), limit, marker.
# Returns 0 when the request was recorded, otherwise the retry time in milliseconds.
_HIT_ALL_OR_NONE = """
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local retry_at = 0
for _, key in ipairs(KEYS) do
    redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
    local count = redis.call('ZCARD', key)
    if count >= limit then
        local oldest = redis.call('ZRANGE', key, count - limit, count - limit, 'WITHSCORES')
        local candidate = tonumber(oldest[2]) + window
        if candidate > retry_at then
            retry_at = candidate
        end
    end
end
if retry_at > 0 then
    return retry_at
end
for _, key in ipairs(KEYS) do
    redis.call('ZADD', key, now, ARGV[4])
    redis.call('PEXPIRE', key, window)
end
return 0
"""


def to_milliseconds(moment: datetime) -> int:
    if moment.tzinfo is None:
        raise ValueError("a rate-limit time needs a time zone")
    return int(moment.timestamp() * 1000)


def from_milliseconds(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000, UTC)


class RollingWindowCounter(Protocol):
    async def hit(
        self, keys: Sequence[str], *, limit: int, window: timedelta, now: datetime
    ) -> datetime | None:
        """Record one request in every counter of `keys` when none of them already holds
        `limit` requests within `window` before `now`; otherwise record nothing.

        Returns None when the request was recorded, else the time from which it would be
        accepted. A Redis failure raises DEPENDENCY_UNAVAILABLE; the limit is never skipped.
        """
        ...


class RedisRollingWindowCounter(RollingWindowCounter):
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def hit(
        self, keys: Sequence[str], *, limit: int, window: timedelta, now: datetime
    ) -> datetime | None:
        if not keys:
            raise ValueError("a rate-limited request needs at least one counter")
        if limit < 1:
            raise ValueError("a rate limit must allow at least one request")
        window_ms = int(window.total_seconds() * 1000)
        if window_ms < 1:
            raise ValueError("a rate-limit window must be positive")
        try:
            raw = await cast(
                Awaitable[object],
                self._redis.eval(
                    _HIT_ALL_OR_NONE,
                    len(keys),
                    *keys,
                    str(to_milliseconds(now)),
                    str(window_ms),
                    str(limit),
                    uuid4().hex,
                ),
            )
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
            raise InvalidDependencyStateError(_DEPENDENCY)
        return None if raw == 0 else from_milliseconds(raw)
