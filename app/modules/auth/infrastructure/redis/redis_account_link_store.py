"""Account-link tokens in Redis (auth.md §2.5; BRQ-01 A12; D-10).

`auth:link:{token_hash}` holds the link as JSON (from_user_id, to_user_id, phone, issued_at)
until the token expires (10 minutes). The key carries only the SHA-256 of the token. Redemption
is one GETDEL, so a token is used at most once; a redemption whose transaction later rolls back
still spends it (the user verifies the phone again).
"""

from datetime import datetime, timedelta

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.modules.auth.domain.interfaces.stores import AccountLinkStore
from app.modules.auth.domain.rules.account_link import PendingAccountLink
from app.modules.auth.infrastructure.redis._account_link_entries import (
    decode_link,
    encode_link,
    link_key,
)

_DEPENDENCY = "redis"
_MILLISECOND = timedelta(milliseconds=1)


class RedisAccountLinkStore(AccountLinkStore):
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def save(self, token_hash: str, link: PendingAccountLink, *, now: datetime) -> None:
        ttl_ms = (link.expires_at - now) // _MILLISECOND
        if ttl_ms <= 0:
            raise ValueError("a link token must expire after now")
        try:
            stored = await self._redis.set(
                link_key(token_hash), encode_link(link), px=ttl_ms, nx=True
            )
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        if not stored:
            # A 256-bit random token never repeats; an existing key is a defect, never reused.
            raise InvalidDependencyStateError(_DEPENDENCY)

    async def take(self, token_hash: str) -> PendingAccountLink | None:
        try:
            raw = await self._redis.getdel(link_key(token_hash))
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        if raw is None:
            return None
        try:
            return decode_link(raw)
        except (TypeError, ValueError, KeyError, UnicodeDecodeError) as exc:
            raise InvalidDependencyStateError(_DEPENDENCY) from exc
