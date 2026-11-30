"""The staff activity key in Redis (auth.md §2.5): `auth:staff_activity:{session_id}` holds the
time of the last authenticated staff request as ISO 8601 UTC, for 30 minutes."""

from datetime import UTC, datetime
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.modules.auth.domain.interfaces.stores import StaffActivityStore
from app.modules.auth.domain.rules.staff_sign_in import STAFF_IDLE_TTL

_DEPENDENCY = "redis"


def staff_activity_key(session_id: UUID) -> str:
    return f"auth:staff_activity:{session_id}"


class RedisStaffActivityStore(StaffActivityStore):
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def record(self, session_id: UUID, *, at: datetime) -> None:
        try:
            await self._redis.set(
                staff_activity_key(session_id),
                at.astimezone(UTC).isoformat(),
                ex=int(STAFF_IDLE_TTL.total_seconds()),
            )
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc

    async def get(self, session_id: UUID) -> datetime | None:
        try:
            raw = await self._redis.get(staff_activity_key(session_id))
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        if raw is None:
            return None
        try:
            text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
            value = datetime.fromisoformat(text)
        except (UnicodeDecodeError, ValueError) as exc:
            raise InvalidDependencyStateError(_DEPENDENCY) from exc
        if value.tzinfo is None:
            raise InvalidDependencyStateError(_DEPENDENCY)
        return value

    async def touch(self, session_id: UUID, *, at: datetime) -> bool:
        try:
            stored = await self._redis.set(
                staff_activity_key(session_id),
                at.astimezone(UTC).isoformat(),
                ex=int(STAFF_IDLE_TTL.total_seconds()),
                xx=True,
            )
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        return bool(stored)
