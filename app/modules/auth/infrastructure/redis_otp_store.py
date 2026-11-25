"""SMS code state in Redis (auth.md §2.5).

Keys (`phone_hmac` and `instance_hmac` are HMAC-SHA-256 under `AUTH_IDENTIFIER_HMAC_KEY`):
- `auth:otp:{otp_request_id}`: the code record (JSON), TTL 5 min;
- `auth:otp:resend:{phone_hmac}`: time of the last code to the number (µs since the epoch), TTL 60 s;
- `auth:otp:count:number:{phone_hmac}`: codes sent to the number, a sorted set of request ids
  scored by their time (µs), TTL 1 h after the last one;
- `auth:otp:count:device:{instance_hmac}`: code requests of the device, the same shape;
- `auth:otp:block:number:{phone_hmac}`, `auth:otp:block:device:{instance_hmac}`: block end (µs),
  TTL until that end.

A code request reads the five limit keys under WATCH, applies `decide_code_request` and writes in
one MULTI; a concurrent change to any of those keys retries the whole check, so two requests can
never pass a limit together. The decision reads the stored times, never only the presence of a
key, so it does not depend on Redis expiring a key at an exact moment.

A code attempt reads the record under WATCH, applies `decide_code_attempt` and writes the
decrement (TTL until the code's expiry) or the deletion in one MULTI; a concurrent attempt on the same record
retries, so a code is redeemed at most once and every wrong code spends exactly one attempt.
"""

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from redis.asyncio.client import Pipeline
from redis.exceptions import RedisError, WatchError

from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.common.rate_limit.hashing import IdentifierHasher
from app.modules.auth.domain.otp import (
    OTP_LIMIT_WINDOW,
    OTP_RESEND_INTERVAL,
    OtpAttemptDecision,
    OtpLimitDecision,
    OtpLimitState,
    OtpPurpose,
    OtpRecord,
    decide_code_attempt,
    decide_code_request,
)
from app.modules.auth.domain.repositories import OtpStore

logger = logging.getLogger(__name__)

_DEPENDENCY = "redis"
# Concurrent requests for one number or one device are rare; past this many conflicts in a row
# the request fails closed instead of looping.
_MAX_WATCH_CONFLICTS = 8


def otp_record_key(otp_request_id: UUID) -> str:
    return f"auth:otp:{otp_request_id}"


def otp_resend_key(phone_hmac: str) -> str:
    return f"auth:otp:resend:{phone_hmac}"


def otp_number_count_key(phone_hmac: str) -> str:
    return f"auth:otp:count:number:{phone_hmac}"


def otp_device_count_key(instance_hmac: str) -> str:
    return f"auth:otp:count:device:{instance_hmac}"


def otp_number_block_key(phone_hmac: str) -> str:
    return f"auth:otp:block:number:{phone_hmac}"


def otp_device_block_key(instance_hmac: str) -> str:
    return f"auth:otp:block:device:{instance_hmac}"


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICROSECOND = timedelta(microseconds=1)


def to_microseconds(moment: datetime) -> int:
    """Exact integer time of a stored limit value; a sorted-set score holds it without loss."""
    if moment.tzinfo is None:
        raise ValueError("an OTP time needs a time zone")
    return (moment - _EPOCH) // _MICROSECOND


def _from_microseconds(value: int | float) -> datetime:
    return _EPOCH + int(value) * _MICROSECOND


def _ttl_ms(until: datetime, now: datetime) -> int:
    return max(1, (until - now) // timedelta(milliseconds=1))


def _optional_moment(raw: object) -> datetime | None:
    if raw is None:
        return None
    text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
    return _from_microseconds(int(text))


def _scored_times(raw: object) -> list[datetime]:
    """The scores of a `ZRANGEBYSCORE ... WITHSCORES` reply as times."""
    if not isinstance(raw, list):
        raise ValueError("a sorted-set reply is not a list")
    times: list[datetime] = []
    for entry in raw:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            raise ValueError("a sorted-set entry is not a (member, score) pair")
        score = entry[1]
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            raise ValueError("a sorted-set score is not a number")
        times.append(_from_microseconds(score))
    return times


def encode_otp_record(record: OtpRecord) -> str:
    return json.dumps(
        {
            "purpose": record.purpose.value,
            "phone": record.phone,
            "user_id": str(record.user_id) if record.user_id is not None else None,
            "code_hash": record.code_hash,
            "attempts_left": record.attempts_left,
            "sent_at": record.sent_at.isoformat(),
        }
    )


def decode_otp_record(otp_request_id: UUID, raw: str | bytes) -> OtpRecord:
    data: dict[str, Any] = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    attempts_left = data["attempts_left"]
    if isinstance(attempts_left, bool) or not isinstance(attempts_left, int):
        raise ValueError("attempts_left is not an integer")
    sent_at = datetime.fromisoformat(str(data["sent_at"]))
    if sent_at.tzinfo is None:
        raise ValueError("sent_at without a time zone")
    user_id = data["user_id"]
    return OtpRecord(
        otp_request_id=otp_request_id,
        purpose=OtpPurpose(data["purpose"]),
        phone=str(data["phone"]),
        user_id=UUID(str(user_id)) if user_id is not None else None,
        code_hash=str(data["code_hash"]),
        attempts_left=attempts_left,
        sent_at=sent_at,
    )


class RedisOtpStore(OtpStore):
    def __init__(self, redis: Redis, identifiers: IdentifierHasher) -> None:
        self._redis = redis
        self._identifiers = identifiers

    async def reserve_code_request(
        self, record: OtpRecord, *, client_instance: str, now: datetime
    ) -> OtpLimitDecision:
        phone_hmac = self._identifiers.digest(record.phone)
        instance_hmac = self._identifiers.digest(client_instance)
        keys = _LimitKeys(phone_hmac, instance_hmac)
        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                for _ in range(_MAX_WATCH_CONFLICTS):
                    try:
                        return await self._reserve_once(pipe, keys, record, now)
                    except WatchError:
                        continue
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        logger.error("otp_limit_check_conflicts attempts=%s", _MAX_WATCH_CONFLICTS)
        raise DependencyUnavailableError(_DEPENDENCY)

    async def delete_code(self, otp_request_id: UUID) -> None:
        try:
            await self._redis.delete(otp_record_key(otp_request_id))
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc

    async def attempt_code(
        self,
        otp_request_id: UUID,
        *,
        purpose: OtpPurpose,
        code_matches: Callable[[str], bool],
        now: datetime,
        owner: UUID | None = None,
    ) -> OtpAttemptDecision:
        key = otp_record_key(otp_request_id)
        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                for _ in range(_MAX_WATCH_CONFLICTS):
                    try:
                        return await self._attempt_once(
                            pipe, key, otp_request_id, purpose, code_matches, now, owner
                        )
                    except WatchError:
                        continue
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        logger.error("otp_attempt_conflicts attempts=%s", _MAX_WATCH_CONFLICTS)
        raise DependencyUnavailableError(_DEPENDENCY)

    @staticmethod
    async def _attempt_once(
        pipe: Pipeline,
        key: str,
        otp_request_id: UUID,
        purpose: OtpPurpose,
        code_matches: Callable[[str], bool],
        now: datetime,
        owner: UUID | None,
    ) -> OtpAttemptDecision:
        await pipe.watch(key)
        raw = await pipe.get(key)
        try:
            record = decode_otp_record(otp_request_id, raw) if raw is not None else None
        except (TypeError, ValueError, KeyError, OverflowError, UnicodeDecodeError) as exc:
            raise InvalidDependencyStateError(_DEPENDENCY) from exc
        decision = decide_code_attempt(
            record, purpose=purpose, code_matches=code_matches, now=now, owner=owner
        )
        if decision.deletes_record:
            pipe.multi()
            pipe.delete(key)
            await pipe.execute()
        elif decision.replacement is not None:
            # The record lives until the code's expiry; the remaining TTL is derived from it
            # rather than kept, so a key that expired meanwhile is never stored without one.
            replacement = decision.replacement
            pipe.multi()
            pipe.set(key, encode_otp_record(replacement), px=_ttl_ms(replacement.expires_at, now))
            await pipe.execute()
        else:
            await pipe.unwatch()
        return decision

    async def _reserve_once(
        self, pipe: Pipeline, keys: _LimitKeys, record: OtpRecord, now: datetime
    ) -> OtpLimitDecision:
        await pipe.watch(*keys.all())
        window_start = to_microseconds(now - OTP_LIMIT_WINDOW)
        raw_device_block, raw_number_block, raw_resend = await pipe.mget(
            keys.device_block, keys.number_block, keys.resend
        )
        raw_number = await pipe.zrangebyscore(
            keys.number_count, f"({window_start}", "+inf", withscores=True
        )
        raw_device = await pipe.zrangebyscore(
            keys.device_count, f"({window_start}", "+inf", withscores=True
        )
        try:
            state = OtpLimitState(
                device_blocked_until=_optional_moment(raw_device_block),
                number_blocked_until=_optional_moment(raw_number_block),
                last_sent_at=_optional_moment(raw_resend),
                number_sent_at=_scored_times(raw_number),
                device_requested_at=_scored_times(raw_device),
            )
        except (TypeError, ValueError, OverflowError, UnicodeDecodeError) as exc:
            raise InvalidDependencyStateError(_DEPENDENCY) from exc
        decision = decide_code_request(state, now)
        if decision.accepted:
            pipe.multi()
            self._record_accepted(pipe, keys, record, now, window_start)
            await pipe.execute()
        elif decision.block_number_until is not None or decision.block_device_until is not None:
            pipe.multi()
            self._record_block(pipe, keys, decision, now)
            await pipe.execute()
        return decision

    @staticmethod
    def _record_accepted(
        pipe: Pipeline, keys: _LimitKeys, record: OtpRecord, now: datetime, window_start: int
    ) -> None:
        now_us = to_microseconds(now)
        member = str(record.otp_request_id)
        window_ms = _ttl_ms(now + OTP_LIMIT_WINDOW, now)
        for counter in (keys.number_count, keys.device_count):
            pipe.zremrangebyscore(counter, "-inf", window_start)
            pipe.zadd(counter, {member: now_us})
            pipe.pexpire(counter, window_ms)
        pipe.set(keys.resend, str(now_us), px=_ttl_ms(now + OTP_RESEND_INTERVAL, now))
        pipe.set(
            otp_record_key(record.otp_request_id),
            encode_otp_record(record),
            px=_ttl_ms(record.expires_at, now),
        )

    @staticmethod
    def _record_block(
        pipe: Pipeline, keys: _LimitKeys, decision: OtpLimitDecision, now: datetime
    ) -> None:
        if decision.block_number_until is not None:
            until = decision.block_number_until
            pipe.set(keys.number_block, str(to_microseconds(until)), px=_ttl_ms(until, now))
        if decision.block_device_until is not None:
            until = decision.block_device_until
            pipe.set(keys.device_block, str(to_microseconds(until)), px=_ttl_ms(until, now))


class _LimitKeys:
    def __init__(self, phone_hmac: str, instance_hmac: str) -> None:
        self.resend = otp_resend_key(phone_hmac)
        self.number_count = otp_number_count_key(phone_hmac)
        self.device_count = otp_device_count_key(instance_hmac)
        self.number_block = otp_number_block_key(phone_hmac)
        self.device_block = otp_device_block_key(instance_hmac)

    def all(self) -> tuple[str, ...]:
        return (
            self.device_block,
            self.number_block,
            self.resend,
            self.number_count,
            self.device_count,
        )
