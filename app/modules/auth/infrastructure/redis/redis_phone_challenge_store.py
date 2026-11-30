"""Phone challenge state in Redis (auth.md §2.5).

Key `auth:phone_challenge:{challenge_id}`: the record (JSON), TTL 30 min from the send time.

A code attempt reads the record under WATCH, applies `decide_challenge_attempt` and writes the
decrement (TTL until the code's expiry) or the deletion in one MULTI; a concurrent attempt on the
same record retries, so a code is redeemed at most once and every wrong code spends exactly one
attempt.
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID

from redis.asyncio import Redis
from redis.asyncio.client import Pipeline
from redis.exceptions import RedisError, WatchError

from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.modules.auth.domain.interfaces.stores import PhoneChallengeStore
from app.modules.auth.domain.rules.phone_challenge import (
    ChallengeAttemptDecision,
    PhoneChallengeRecord,
    decide_challenge_attempt,
)
from app.modules.auth.infrastructure.redis._phone_challenge_entries import (
    decode_phone_challenge,
    encode_phone_challenge,
    phone_challenge_key,
)

logger = logging.getLogger(__name__)

_DEPENDENCY = "redis"
# Concurrent attempts on one challenge are rare; past this many conflicts in a row the attempt
# fails closed instead of looping.
_MAX_WATCH_CONFLICTS = 8


def _ttl_ms(until: datetime, now: datetime) -> int:
    return max(1, (until - now) // timedelta(milliseconds=1))


class RedisPhoneChallengeStore(PhoneChallengeStore):
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def save(self, record: PhoneChallengeRecord, *, now: datetime) -> None:
        try:
            await self._redis.set(
                phone_challenge_key(record.challenge_id),
                encode_phone_challenge(record),
                px=_ttl_ms(record.expires_at, now),
            )
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc

    async def delete(self, challenge_id: UUID) -> None:
        try:
            await self._redis.delete(phone_challenge_key(challenge_id))
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc

    async def attempt(
        self,
        challenge_id: UUID,
        *,
        code_matches: Callable[[str], bool],
        now: datetime,
    ) -> ChallengeAttemptDecision:
        key = phone_challenge_key(challenge_id)
        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                for _ in range(_MAX_WATCH_CONFLICTS):
                    try:
                        return await self._attempt_once(pipe, key, challenge_id, code_matches, now)
                    except WatchError:
                        continue
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        logger.error("phone_challenge_attempt_conflicts attempts=%s", _MAX_WATCH_CONFLICTS)
        raise DependencyUnavailableError(_DEPENDENCY)

    @staticmethod
    async def _attempt_once(
        pipe: Pipeline,
        key: str,
        challenge_id: UUID,
        code_matches: Callable[[str], bool],
        now: datetime,
    ) -> ChallengeAttemptDecision:
        await pipe.watch(key)
        raw = await pipe.get(key)
        try:
            record = decode_phone_challenge(challenge_id, raw) if raw is not None else None
        except (TypeError, ValueError, KeyError, OverflowError, UnicodeDecodeError) as exc:
            raise InvalidDependencyStateError(_DEPENDENCY) from exc
        decision = decide_challenge_attempt(record, code_matches=code_matches, now=now)
        if decision.deletes_record:
            pipe.multi()
            pipe.delete(key)
            await pipe.execute()
        elif decision.replacement is not None:
            replacement = decision.replacement
            pipe.multi()
            pipe.set(
                key, encode_phone_challenge(replacement), px=_ttl_ms(replacement.expires_at, now)
            )
            await pipe.execute()
        else:
            await pipe.unwatch()
        return decision
