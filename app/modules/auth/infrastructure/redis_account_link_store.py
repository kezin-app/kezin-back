"""Account-link tokens in Redis (auth.md §2.5; BRQ-01 A12; D-10).

`auth:link:{token_hash}` holds the link as JSON (from_user_id, to_user_id, phone, issued_at)
until the token expires (10 minutes). The key carries only the SHA-256 of the token. Redemption
is one GETDEL, so a token is used at most once; a redemption whose transaction later rolls back
still spends it (the user verifies the phone again).
"""

import json
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.modules.auth.domain.account_link import PendingAccountLink
from app.modules.auth.domain.otp import is_e164_phone
from app.modules.auth.domain.repositories import AccountLinkStore

_DEPENDENCY = "redis"
_MILLISECOND = timedelta(milliseconds=1)


def link_key(token_hash: str) -> str:
    return f"auth:link:{token_hash}"


def encode_link(link: PendingAccountLink) -> str:
    return json.dumps(
        {
            "from_user_id": str(link.from_user_id),
            "to_user_id": str(link.to_user_id),
            "phone": link.phone,
            "issued_at": link.issued_at.isoformat(),
        }
    )


def _user_id(value: object) -> UUID:
    if not isinstance(value, str):
        raise ValueError("a user id is not a string")
    return UUID(value)


def decode_link(raw: str | bytes) -> PendingAccountLink:
    """Read a stored entry; anything that does not describe one link raises."""
    data: dict[str, Any] = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    if not isinstance(data, dict):
        raise ValueError("a link entry is not an object")
    from_user_id = _user_id(data["from_user_id"])
    to_user_id = _user_id(data["to_user_id"])
    if from_user_id == to_user_id:
        raise ValueError("a link joins an account to itself")
    phone = data["phone"]
    if not isinstance(phone, str) or not is_e164_phone(phone):
        raise ValueError("phone is not an E.164 number")
    issued_raw = data["issued_at"]
    if not isinstance(issued_raw, str):
        raise ValueError("issued_at is not a string")
    issued_at = datetime.fromisoformat(issued_raw)
    if issued_at.utcoffset() != timedelta(0):
        raise ValueError("issued_at is not in UTC")
    return PendingAccountLink(
        from_user_id=from_user_id, to_user_id=to_user_id, phone=phone, issued_at=issued_at
    )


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
