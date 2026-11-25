"""Code attempts on the Redis OTP store against the stack's Redis (story 2-5).

Concurrent attempts run on separate connections, so the WATCH/MULTI path is exercised for real.
"""

import asyncio
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from redis.asyncio import Redis

from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.common.rate_limit.hashing import IdentifierHasher
from app.modules.auth.domain.rules.otp import OtpAttemptOutcome, OtpPurpose, OtpRecord
from app.modules.auth.infrastructure.integrations.hmac_otp_code_hasher import HmacOtpCodeHasher
from app.modules.auth.infrastructure.redis._otp_entries import (
    decode_otp_record,
    encode_otp_record,
    otp_record_key,
)
from app.modules.auth.infrastructure.redis.redis_otp_store import RedisOtpStore

pytestmark = pytest.mark.integration

T0 = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
CODE = "123456"
CODES = HmacOtpCodeHasher("synthetic-integration-otp-key")
IDENTIFIERS = IdentifierHasher("synthetic-integration-identifier-key-32-bytes")

Scenario = Callable[[Redis, Callable[[], Redis]], Awaitable[None]]


def _run(integration_settings: Any, scenario: Scenario) -> None:
    async def runner() -> None:
        opened: list[Redis] = []

        def connect() -> Redis:
            redis = Redis.from_url(integration_settings.redis_url, decode_responses=False)
            opened.append(redis)
            return redis

        redis = connect()
        try:
            await redis.flushdb()
            await scenario(redis, connect)
        finally:
            await redis.flushdb()
            for connection in opened:
                await connection.aclose()

    asyncio.run(runner())


def _record(purpose: OtpPurpose = OtpPurpose.SIGN_IN) -> OtpRecord:
    return OtpRecord(
        otp_request_id=uuid4(),
        purpose=purpose,
        phone="+77010000042",
        user_id=None,
        code_hash=CODES.hash(CODE),
        attempts_left=3,
        sent_at=T0,
    )


async def _store_record(redis: Redis, record: OtpRecord) -> None:
    await redis.set(otp_record_key(record.otp_request_id), encode_otp_record(record), px=300_000)


def _attempt(store: RedisOtpStore, record: OtpRecord, code: str, now: datetime = T0) -> Any:
    return store.attempt_code(
        record.otp_request_id,
        purpose=OtpPurpose.SIGN_IN,
        code_matches=lambda code_hash: CODES.matches(code, code_hash),
        now=now,
    )


def test_concurrent_correct_codes_redeem_the_record_once(integration_settings: Any) -> None:
    async def scenario(redis: Redis, connect: Callable[[], Redis]) -> None:
        record = _record()
        await _store_record(redis, record)
        stores = [RedisOtpStore(connect(), IDENTIFIERS) for _ in range(5)]

        decisions = await asyncio.gather(*(_attempt(store, record, CODE) for store in stores))

        outcomes = Counter(decision.outcome for decision in decisions)
        assert outcomes == {OtpAttemptOutcome.VERIFIED: 1, OtpAttemptOutcome.NOT_FOUND: 4}
        assert not await redis.exists(otp_record_key(record.otp_request_id))

    _run(integration_settings, scenario)


def test_concurrent_wrong_codes_each_spend_one_attempt(integration_settings: Any) -> None:
    async def scenario(redis: Redis, connect: Callable[[], Redis]) -> None:
        record = _record()
        await _store_record(redis, record)
        stores = [RedisOtpStore(connect(), IDENTIFIERS) for _ in range(4)]

        decisions = await asyncio.gather(*(_attempt(store, record, "000000") for store in stores))

        assert sorted((d.outcome.value, d.attempts_left or 0) for d in decisions) == [
            ("invalid", 1),
            ("invalid", 2),
            ("invalidated", 0),
            ("not_found", 0),
        ]
        assert not await redis.exists(otp_record_key(record.otp_request_id))

    _run(integration_settings, scenario)


def test_a_wrong_code_keeps_the_record_until_the_code_expires(integration_settings: Any) -> None:
    async def scenario(redis: Redis, _connect: Callable[[], Redis]) -> None:
        record = _record()
        await _store_record(redis, record)
        store = RedisOtpStore(redis, IDENTIFIERS)

        decision = await _attempt(store, record, "000000", now=T0 + timedelta(minutes=2))

        assert decision.outcome is OtpAttemptOutcome.INVALID
        key = otp_record_key(record.otp_request_id)
        stored = decode_otp_record(record.otp_request_id, await redis.get(key))
        assert stored.attempts_left == 2
        assert stored.code_hash == record.code_hash
        assert 179_000 < await redis.pttl(key) <= 180_000

    _run(integration_settings, scenario)


def test_a_record_of_another_purpose_is_not_found_and_untouched(
    integration_settings: Any,
) -> None:
    async def scenario(redis: Redis, _connect: Callable[[], Redis]) -> None:
        record = _record(OtpPurpose.VERIFY_PHONE)
        await _store_record(redis, record)
        store = RedisOtpStore(redis, IDENTIFIERS)

        decision = await _attempt(store, record, CODE)

        assert decision.outcome is OtpAttemptOutcome.NOT_FOUND
        stored = decode_otp_record(
            record.otp_request_id, await redis.get(otp_record_key(record.otp_request_id))
        )
        assert stored.attempts_left == 3

    _run(integration_settings, scenario)


def test_a_malformed_record_is_a_dependency_failure(integration_settings: Any) -> None:
    async def scenario(redis: Redis, _connect: Callable[[], Redis]) -> None:
        record = _record()
        await redis.set(otp_record_key(record.otp_request_id), b"{not json", px=300_000)
        store = RedisOtpStore(redis, IDENTIFIERS)

        with pytest.raises(InvalidDependencyStateError):
            await _attempt(store, record, CODE)

    _run(integration_settings, scenario)


def test_an_unreachable_redis_is_a_dependency_failure() -> None:
    async def scenario() -> None:
        broken = Redis.from_url("redis://127.0.0.1:9/0", socket_connect_timeout=0.2)
        try:
            with pytest.raises(DependencyUnavailableError):
                await _attempt(RedisOtpStore(broken, IDENTIFIERS), _record(), CODE)
        finally:
            await broken.aclose()

    asyncio.run(scenario())
