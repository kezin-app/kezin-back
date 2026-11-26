"""Registration tokens in Redis (auth.md §2.5; Q-E2-1).

`auth:registration:{token_hash}` holds the verified identity as JSON (provider, subject, phone,
email, verified_at) until the token expires (30 minutes). The key carries only the SHA-256 of the
token. Redemption is one GETDEL, so a token is used at most once; a redemption whose caller later
rolls back still spends it (the user signs in again).
"""

from datetime import datetime, timedelta

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.modules.auth.domain.interfaces.stores import RegistrationTokenStore
from app.modules.auth.domain.rules.registration import PendingRegistration
from app.modules.auth.infrastructure.redis._registration_entries import (
    decode_registration,
    encode_registration,
    registration_key,
)

_DEPENDENCY = "redis"
_MILLISECOND = timedelta(milliseconds=1)


class RedisRegistrationTokenStore(RegistrationTokenStore):
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def save(
        self, token_hash: str, registration: PendingRegistration, *, now: datetime
    ) -> None:
        ttl_ms = (registration.expires_at - now) // _MILLISECOND
        if ttl_ms <= 0:
            raise ValueError("a registration token must expire after now")
        try:
            stored = await self._redis.set(
                registration_key(token_hash), encode_registration(registration), px=ttl_ms, nx=True
            )
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        if not stored:
            # A 256-bit random token never repeats; an existing key is a defect, never reused.
            raise InvalidDependencyStateError(_DEPENDENCY)

    async def take(self, token_hash: str) -> PendingRegistration | None:
        try:
            raw = await self._redis.getdel(registration_key(token_hash))
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        if raw is None:
            return None
        try:
            return decode_registration(raw)
        except (TypeError, ValueError, KeyError, UnicodeDecodeError) as exc:
            raise InvalidDependencyStateError(_DEPENDENCY) from exc
