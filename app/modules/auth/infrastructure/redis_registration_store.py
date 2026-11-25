"""Registration tokens in Redis (auth.md §2.5; Q-E2-1).

`auth:registration:{token_hash}` holds the verified identity as JSON (provider, subject, phone,
email, verified_at) until the token expires (30 minutes). The key carries only the SHA-256 of the
token. Redemption is one GETDEL, so a token is used at most once; a redemption whose caller later
rolls back still spends it (the user signs in again).
"""

import json
from datetime import datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.domain.registration import PendingRegistration
from app.modules.auth.domain.repositories import RegistrationTokenStore

_DEPENDENCY = "redis"
_MILLISECOND = timedelta(milliseconds=1)


def registration_key(token_hash: str) -> str:
    return f"auth:registration:{token_hash}"


def encode_registration(registration: PendingRegistration) -> str:
    return json.dumps(
        {
            "provider": registration.provider.value,
            "subject": registration.subject,
            "phone": registration.phone,
            "email": registration.email,
            "verified_at": registration.verified_at.isoformat(),
        }
    )


def _optional_text(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("an optional text field is not a string")
    return value


def decode_registration(raw: str | bytes) -> PendingRegistration:
    """Read a stored entry; anything that does not describe one verified identity raises."""
    data: dict[str, Any] = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    if not isinstance(data, dict):
        raise ValueError("a registration entry is not an object")
    provider = AuthIdentityProvider(data["provider"])
    subject = data["subject"]
    if not isinstance(subject, str) or not subject:
        raise ValueError("subject is not a non-empty string")
    verified_raw = data["verified_at"]
    if not isinstance(verified_raw, str):
        raise ValueError("verified_at is not a string")
    verified_at = datetime.fromisoformat(verified_raw)
    if verified_at.utcoffset() != timedelta(0):
        raise ValueError("verified_at is not in UTC")
    phone = _optional_text(data["phone"])
    if provider is AuthIdentityProvider.PHONE:
        if phone != subject:
            raise ValueError("a phone identity's phone differs from its subject")
    elif phone is not None:
        raise ValueError("a provider identity carries a phone")
    return PendingRegistration(
        provider=provider,
        subject=subject,
        phone=phone,
        email=_optional_text(data["email"]),
        verified_at=verified_at,
    )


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
