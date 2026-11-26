"""The Redis OTP store and the rolling-window counter against the stack's Redis.

Times are passed explicitly, so every boundary is exact without waiting.
"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from redis.asyncio import Redis

from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.common.rate_limit.hashing import IdentifierHasher
from app.common.rate_limit.store import RedisRollingWindowCounter
from app.modules.auth.domain.rules.otp import OtpPurpose, OtpRecord, OtpRefusal
from app.modules.auth.infrastructure.redis._otp_entries import (
    decode_otp_record,
    otp_device_block_key,
    otp_device_count_key,
    otp_number_block_key,
    otp_number_count_key,
    otp_record_key,
    otp_resend_key,
    to_microseconds,
)
from app.modules.auth.infrastructure.redis.redis_otp_store import RedisOtpStore

pytestmark = pytest.mark.integration

T0 = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
PHONE = "+77010000042"
INSTANCE = "synthetic-instance-0001"
HASHER = IdentifierHasher("synthetic-integration-identifier-key-32-bytes")

Scenario = Callable[[Redis], Awaitable[None]]


def _run(integration_settings: Any, scenario: Scenario) -> None:
    async def runner() -> None:
        redis = Redis.from_url(integration_settings.redis_url, decode_responses=False)
        try:
            await redis.flushdb()
            await scenario(redis)
        finally:
            await redis.flushdb()
            await redis.aclose()

    asyncio.run(runner())


def _record(at: datetime, phone: str = PHONE) -> OtpRecord:
    return OtpRecord(
        otp_request_id=uuid4(),
        purpose=OtpPurpose.SIGN_IN,
        phone=phone,
        user_id=None,
        code_hash="0" * 64,
        attempts_left=3,
        sent_at=at,
    )


def test_an_accepted_request_writes_the_section_2_5_keys(integration_settings: Any) -> None:
    async def scenario(redis: Redis) -> None:
        store = RedisOtpStore(redis, HASHER)
        record = _record(T0)

        decision = await store.reserve_code_request(record, client_instance=INSTANCE, now=T0)

        assert decision.accepted
        phone_hmac, instance_hmac = HASHER.digest(PHONE), HASHER.digest(INSTANCE)
        raw = await redis.get(otp_record_key(record.otp_request_id))
        assert decode_otp_record(record.otp_request_id, raw) == record
        assert 299_000 < await redis.pttl(otp_record_key(record.otp_request_id)) <= 300_000
        assert await redis.get(otp_resend_key(phone_hmac)) == str(to_microseconds(T0)).encode()
        assert 59_000 < await redis.pttl(otp_resend_key(phone_hmac)) <= 60_000
        for key in (otp_number_count_key(phone_hmac), otp_device_count_key(instance_hmac)):
            assert await redis.zrange(key, 0, -1) == [str(record.otp_request_id).encode()]
            assert 3_599_000 < await redis.pttl(key) <= 3_600_000
        keys = [key.decode() for key in await redis.keys("*")]
        assert all(PHONE not in key and INSTANCE not in key for key in keys)

    _run(integration_settings, scenario)


@pytest.mark.parametrize(("seconds", "accepted"), [(59, False), (60, True)])
def test_resend_boundary(integration_settings: Any, seconds: int, accepted: bool) -> None:
    async def scenario(redis: Redis) -> None:
        store = RedisOtpStore(redis, HASHER)
        await store.reserve_code_request(_record(T0), client_instance=INSTANCE, now=T0)
        later = T0 + timedelta(seconds=seconds)

        decision = await store.reserve_code_request(
            _record(later), client_instance=INSTANCE, now=later
        )

        assert decision.accepted is accepted
        if not accepted:
            assert decision.refusal is OtpRefusal.RESEND_TOO_EARLY
            assert decision.retry_at == T0 + timedelta(seconds=60)

    _run(integration_settings, scenario)


def test_the_sixth_code_per_number_blocks_it_and_the_block_holds(
    integration_settings: Any,
) -> None:
    async def scenario(redis: Redis) -> None:
        store = RedisOtpStore(redis, HASHER)
        now = T0
        for index in range(5):
            decision = await store.reserve_code_request(
                _record(now), client_instance=f"{INSTANCE}-{index}", now=now
            )
            assert decision.accepted, index
            now += timedelta(minutes=5)

        sixth = await store.reserve_code_request(_record(now), client_instance=INSTANCE, now=now)

        assert sixth.refusal is OtpRefusal.NUMBER_LIMIT_REACHED
        assert sixth.retry_at == now + timedelta(hours=1)
        block_key = otp_number_block_key(HASHER.digest(PHONE))
        assert await redis.get(block_key) == str(to_microseconds(sixth.retry_at)).encode()
        assert 3_599_000 < await redis.pttl(block_key) <= 3_600_000
        assert await redis.zcard(otp_number_count_key(HASHER.digest(PHONE))) == 5
        assert await redis.zcard(otp_device_count_key(HASHER.digest(INSTANCE))) == 0
        # The first codes leave the window, but the block decides until it ends.
        later = now + timedelta(minutes=59)
        blocked = await store.reserve_code_request(
            _record(later), client_instance=INSTANCE, now=later
        )
        assert (blocked.refusal, blocked.retry_at) == (sixth.refusal, sixth.retry_at)
        assert sixth.retry_at is not None
        free = await store.reserve_code_request(
            _record(sixth.retry_at), client_instance=INSTANCE, now=sixth.retry_at
        )
        assert free.accepted

    _run(integration_settings, scenario)


def test_the_eleventh_device_request_blocks_the_device(integration_settings: Any) -> None:
    async def scenario(redis: Redis) -> None:
        store = RedisOtpStore(redis, HASHER)
        now = T0
        for index in range(10):
            phone = f"+7701000{index:04d}"
            decision = await store.reserve_code_request(
                _record(now, phone), client_instance=INSTANCE, now=now
            )
            assert decision.accepted, index
            now += timedelta(minutes=1)

        eleventh = await store.reserve_code_request(
            _record(now, "+77019999999"), client_instance=INSTANCE, now=now
        )

        assert eleventh.refusal is OtpRefusal.DEVICE_LIMIT_REACHED
        assert eleventh.retry_at == now + timedelta(hours=1)
        block_key = otp_device_block_key(HASHER.digest(INSTANCE))
        assert await redis.exists(block_key) == 1
        other = await store.reserve_code_request(
            _record(now, "+77019999999"), client_instance="synthetic-instance-0002", now=now
        )
        assert other.accepted

    _run(integration_settings, scenario)


def test_concurrent_requests_for_one_number_send_one_code(integration_settings: Any) -> None:
    async def scenario(redis: Redis) -> None:
        stores = [RedisOtpStore(redis, HASHER) for _ in range(8)]

        decisions = await asyncio.gather(
            *(
                store.reserve_code_request(
                    _record(T0), client_instance=f"{INSTANCE}-{index}", now=T0
                )
                for index, store in enumerate(stores)
            )
        )

        assert sum(decision.accepted for decision in decisions) == 1
        assert {decision.refusal for decision in decisions if not decision.accepted} == {
            OtpRefusal.RESEND_TOO_EARLY
        }
        assert await redis.zcard(otp_number_count_key(HASHER.digest(PHONE))) == 1

    _run(integration_settings, scenario)


def test_a_malformed_limit_entry_is_a_dependency_failure(integration_settings: Any) -> None:
    async def scenario(redis: Redis) -> None:
        await redis.set(otp_resend_key(HASHER.digest(PHONE)), "not-a-time")

        with pytest.raises(InvalidDependencyStateError):
            await RedisOtpStore(redis, HASHER).reserve_code_request(
                _record(T0), client_instance=INSTANCE, now=T0
            )

    _run(integration_settings, scenario)


def test_an_unreachable_redis_is_a_dependency_failure() -> None:
    async def scenario() -> None:
        redis = Redis.from_url("redis://127.0.0.1:9/0", socket_connect_timeout=0.2)
        try:
            with pytest.raises(DependencyUnavailableError):
                await RedisOtpStore(redis, HASHER).reserve_code_request(
                    _record(T0), client_instance=INSTANCE, now=T0
                )
            with pytest.raises(DependencyUnavailableError):
                await RedisRollingWindowCounter(redis).hit(
                    ["k"], limit=1, window=timedelta(minutes=1), now=T0
                )
        finally:
            await redis.aclose()

    asyncio.run(scenario())


def test_delete_code_removes_the_record(integration_settings: Any) -> None:
    async def scenario(redis: Redis) -> None:
        store = RedisOtpStore(redis, HASHER)
        record = _record(T0)
        await store.reserve_code_request(record, client_instance=INSTANCE, now=T0)

        await store.delete_code(record.otp_request_id)

        assert await redis.exists(otp_record_key(record.otp_request_id)) == 0
        assert await redis.zcard(otp_number_count_key(HASHER.digest(PHONE))) == 1

    _run(integration_settings, scenario)


def test_rolling_window_counter_allows_sixty_and_refuses_the_sixty_first(
    integration_settings: Any,
) -> None:
    async def scenario(redis: Redis) -> None:
        counter = RedisRollingWindowCounter(redis)
        window = timedelta(minutes=1)
        first_at = T0
        for index in range(60):
            now = first_at + timedelta(milliseconds=500 * index)
            assert await counter.hit(["a", "b"], limit=60, window=window, now=now) is None, index

        refused_at = first_at + timedelta(seconds=45)
        retry_at = await counter.hit(["a", "b"], limit=60, window=window, now=refused_at)

        assert retry_at == first_at + window
        assert await redis.zcard("a") == 60
        just_before = first_at + window - timedelta(milliseconds=1)
        assert await counter.hit(["a"], limit=60, window=window, now=just_before) == retry_at
        assert await counter.hit(["a"], limit=60, window=window, now=first_at + window) is None

    _run(integration_settings, scenario)


def test_rolling_window_counter_refuses_when_any_counter_is_full(
    integration_settings: Any,
) -> None:
    async def scenario(redis: Redis) -> None:
        counter = RedisRollingWindowCounter(redis)
        window = timedelta(minutes=1)
        assert await counter.hit(["full"], limit=1, window=window, now=T0) is None

        retry_at = await counter.hit(
            ["empty", "full"], limit=1, window=window, now=T0 + timedelta(seconds=1)
        )

        assert retry_at == T0 + window
        assert await redis.exists("empty") == 0

    _run(integration_settings, scenario)
