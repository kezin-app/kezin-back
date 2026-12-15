"""Failed staff sign-ins of an e-mail without a staff account (BRQ-13 A16, D-39):
`auth:staff_unknown_sign_in:{sha256 of the normalized e-mail}` holds the count and the lock end as
JSON. The e-mail itself is never stored."""

import hashlib
import json
from datetime import UTC, datetime

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.modules.auth.domain.interfaces.stores import UnknownEmailAttemptStore
from app.modules.auth.domain.rules.staff_sign_in import (
    UNKNOWN_EMAIL_ATTEMPTS_TTL,
    FailedAttemptOutcome,
)

_DEPENDENCY = "redis"


def unknown_email_attempts_key(email: str) -> str:
    return f"auth:staff_unknown_sign_in:{hashlib.sha256(email.encode('utf-8')).hexdigest()}"


class RedisUnknownEmailAttemptStore(UnknownEmailAttemptStore):
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def get(self, email: str) -> FailedAttemptOutcome | None:
        try:
            raw = await self._redis.get(unknown_email_attempts_key(email))
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        if raw is None:
            return None
        try:
            entry = json.loads(raw)
            locked_until = entry["locked_until"]
            return FailedAttemptOutcome(
                failed_attempts=int(entry["failed_attempts"]),
                locked_until=(
                    None if locked_until is None else datetime.fromisoformat(locked_until)
                ),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidDependencyStateError(_DEPENDENCY) from exc

    async def save(self, email: str, attempts: FailedAttemptOutcome) -> None:
        locked_until = attempts.locked_until
        value = json.dumps(
            {
                "failed_attempts": attempts.failed_attempts,
                "locked_until": (
                    None if locked_until is None else locked_until.astimezone(UTC).isoformat()
                ),
            }
        )
        try:
            await self._redis.set(
                unknown_email_attempts_key(email),
                value,
                ex=int(UNKNOWN_EMAIL_ATTEMPTS_TTL.total_seconds()),
            )
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
