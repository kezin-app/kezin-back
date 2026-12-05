"""Redis state of the chats realtime channel and the send limit (chats.md §2; AD-13).

Keys (Decision D-CHT-20):
- `chats:rate:{author_id}`: sorted set of the author's accepted sends, scored by time in ms.
- `chats:pause:{author_id}`: set for 60 s by the send that found the window full.
- `chats:presence:{chat_id}`: sorted set of `{user_id}:{connection_id}`, scored by the time in ms
  until which that socket's subscription counts as live (written by the socket, story 19-8).
- `chats:sockets:{user_id}`: the user's live sockets; it exists while the user has one.
- `chats:user:{user_id}`: the pub/sub channel of the user's sockets.

Times come from the caller's clock. No message text and no frame is logged.
"""

import json
from collections.abc import Awaitable, Collection, Sequence
from datetime import datetime, timedelta
from typing import Final, cast
from uuid import UUID, uuid4

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.common.rate_limit.store import from_milliseconds, to_milliseconds
from app.modules.chats.domain.interfaces.stores import RealtimeFrame

_DEPENDENCY: Final = "redis"

# KEYS: rate, pause. ARGV: now (ms), window (ms), limit, pause (ms), marker.
# Returns 0 when the send was recorded, else retry_at in ms.
_HIT_SEND_RATE: Final = """
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local pause = tonumber(ARGV[4])
local paused_for = redis.call('PTTL', KEYS[2])
if paused_for > 0 then
    return now + paused_for
end
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - window)
if redis.call('ZCARD', KEYS[1]) >= limit then
    redis.call('SET', KEYS[2], '1', 'PX', pause)
    return now + pause
end
redis.call('ZADD', KEYS[1], now, ARGV[5])
redis.call('PEXPIRE', KEYS[1], window)
return 0
"""


def _rate_key(author_id: UUID) -> str:
    return f"chats:rate:{author_id}"


def _pause_key(author_id: UUID) -> str:
    return f"chats:pause:{author_id}"


def _presence_key(chat_id: UUID) -> str:
    return f"chats:presence:{chat_id}"


def _sockets_key(user_id: UUID) -> str:
    return f"chats:sockets:{user_id}"


def _user_channel(user_id: UUID) -> str:
    return f"chats:user:{user_id}"


def _milliseconds(duration: timedelta) -> int:
    return int(duration.total_seconds() * 1000)


class RedisChatRealtimeStore:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def hit_send_rate(
        self, author_id: UUID, *, now: datetime, limit: int, window: timedelta, pause: timedelta
    ) -> datetime | None:
        try:
            raw = await cast(
                Awaitable[object],
                self._redis.eval(
                    _HIT_SEND_RATE,
                    2,
                    _rate_key(author_id),
                    _pause_key(author_id),
                    str(to_milliseconds(now)),
                    str(_milliseconds(window)),
                    str(limit),
                    str(_milliseconds(pause)),
                    uuid4().hex,
                ),
            )
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
            raise InvalidDependencyStateError(_DEPENDENCY)
        return None if raw == 0 else from_milliseconds(raw)

    async def list_present_user_ids(
        self, chat_id: UUID, user_ids: Collection[UUID], *, now: datetime
    ) -> frozenset[UUID]:
        if not user_ids:
            return frozenset()
        try:
            members = await self._redis.zrangebyscore(
                _presence_key(chat_id), f"({to_milliseconds(now)}", "+inf"
            )
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        wanted = {str(user_id): user_id for user_id in user_ids}
        present: set[UUID] = set()
        for member in members:
            text = member.decode() if isinstance(member, bytes) else str(member)
            user_id = wanted.get(text.split(":", 1)[0])
            if user_id is not None:
                present.add(user_id)
        return frozenset(present)

    async def list_connected_user_ids(self, user_ids: Collection[UUID]) -> frozenset[UUID]:
        ordered = list(user_ids)
        if not ordered:
            return frozenset()
        try:
            async with self._redis.pipeline(transaction=False) as pipe:
                for user_id in ordered:
                    pipe.exists(_sockets_key(user_id))
                found = await pipe.execute()
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        return frozenset(user_id for user_id, count in zip(ordered, found, strict=True) if count)

    async def publish(self, frames: Sequence[RealtimeFrame]) -> None:
        if not frames:
            return
        try:
            async with self._redis.pipeline(transaction=False) as pipe:
                for item in frames:
                    pipe.publish(
                        _user_channel(item.user_id),
                        json.dumps(item.frame, ensure_ascii=False, separators=(",", ":")),
                    )
                await pipe.execute()
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
