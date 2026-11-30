"""`PhoneChallengeService` on Redis with the real SMS port double (admin foundation story 13-2)."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.phone_challenge import (
    PhoneChallengeDeliveryFailed,
    PhoneChallengeExpired,
    PhoneChallengeNoPhone,
)
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.auth.infrastructure.integrations.hmac_otp_code_hasher import HmacOtpCodeHasher
from app.modules.auth.infrastructure.integrations.secrets_otp_code_generator import (
    generate_otp_code,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import AuthIdentityModel
from app.modules.auth.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAuthRepository,
)
from app.modules.auth.infrastructure.redis.redis_phone_challenge_store import (
    RedisPhoneChallengeStore,
)
from app.modules.auth.public.phone_challenge_service import AuthPhoneChallengeService
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from app.modules.users.public.account_reader import UsersAccountReader
from tests.auth.fakes import SmsProviderSpy
from tests.integration_helpers import app_profile_fields

pytestmark = pytest.mark.integration

PHONE = "+77011234567"


def _run[T](
    settings: Any,
    scenario: Callable[[AuthPhoneChallengeService, Redis, SmsProviderSpy], Awaitable[T]],
    *,
    sms: SmsProviderSpy | None = None,
    clock: Callable[[], datetime] | None = None,
) -> T:
    async def runner() -> T:
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        provider = sms or SmsProviderSpy()
        service = AuthPhoneChallengeService(
            repository_for=SqlAlchemyAuthRepository,
            account_reader_for=UsersAccountReader,
            store=RedisPhoneChallengeStore(redis),
            code_hasher=HmacOtpCodeHasher(settings.auth_otp_hmac_key),
            sms_provider=provider,
            code_generator=generate_otp_code,
            dev_otp_code=None,
            **({"clock": clock} if clock else {}),
        )
        try:
            return await scenario(service, redis, provider)
        finally:
            await redis.aclose()

    return asyncio.run(runner())


async def _user(
    maker: async_sessionmaker[AsyncSession], *, phone: str | None = PHONE, language: str = "kk"
) -> UUID:
    user_id = uuid4()
    async with maker() as session:
        session.add(
            UserModel(
                **{**app_profile_fields(), "effective_language": language},
                id=user_id,
                role="user",
                status="active",
                authorization_version=1,
                created_at=datetime.now(UTC),
            )
        )
        await session.flush()
        if phone is not None:
            session.add(
                AuthIdentityModel(
                    user_id=user_id,
                    provider="phone",
                    subject=f"{phone[:-6]}{uuid4().int % 10**6:06d}",
                    verified_at=datetime.now(UTC),
                )
            )
        await session.commit()
    return user_id


def _code(sms: SmsProviderSpy) -> str:
    text = sms.messages[-1].text
    return next(word.strip(".") for word in text.split() if word.strip(".").isdigit())


def test_send_stores_a_hashed_challenge_with_a_30_minute_ttl_and_sms_in_the_owners_language(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(
        service: AuthPhoneChallengeService, redis: Redis, sms: SmsProviderSpy
    ) -> None:
        user_id = await _user(integration_session_maker)
        async with integration_session_maker() as session:
            challenge = await service.send_code(session, user_id)

        raw = await redis.get(f"auth:phone_challenge:{challenge.challenge_id}")
        assert raw is not None
        stored = json.loads(raw)
        code = _code(sms)
        assert set(stored) == {"user_id", "code_hash", "attempts_left", "sent_at"}
        assert stored["user_id"] == str(user_id) and stored["attempts_left"] == 5
        assert code not in raw.decode() and len(code) == 6
        ttl = await redis.ttl(f"auth:phone_challenge:{challenge.challenge_id}")
        assert 29 * 60 <= ttl <= 30 * 60
        assert challenge.expires_at - datetime.now(UTC) <= timedelta(minutes=30)
        assert sms.messages[0].text.startswith("Kezin коды:")

    _run(integration_settings, scenario)


def test_the_right_code_verifies_once_and_a_wrong_one_spends_attempts(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(
        service: AuthPhoneChallengeService, redis: Redis, sms: SmsProviderSpy
    ) -> None:
        user_id = await _user(integration_session_maker)
        async with integration_session_maker() as session:
            challenge = await service.send_code(session, user_id)
            code = _code(sms)
            wrong = "000000" if code != "000000" else "111111"
            assert await service.verify(session, challenge.challenge_id, wrong) is False
            raw = await redis.get(f"auth:phone_challenge:{challenge.challenge_id}")
            assert raw is not None and json.loads(raw)["attempts_left"] == 4
            assert await service.verify(session, challenge.challenge_id, code) is True
            with pytest.raises(PhoneChallengeExpired):
                await service.verify(session, challenge.challenge_id, code)

    _run(integration_settings, scenario)


def test_five_wrong_codes_spend_the_challenge_even_for_the_right_code(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(
        service: AuthPhoneChallengeService, redis: Redis, sms: SmsProviderSpy
    ) -> None:
        user_id = await _user(integration_session_maker)
        async with integration_session_maker() as session:
            challenge = await service.send_code(session, user_id)
            code = _code(sms)
            wrong = "000000" if code != "000000" else "111111"
            results = [
                await service.verify(session, challenge.challenge_id, wrong) for _ in range(5)
            ]
            assert results == [False] * 5
            assert await redis.get(f"auth:phone_challenge:{challenge.challenge_id}") is None
            with pytest.raises(PhoneChallengeExpired):
                await service.verify(session, challenge.challenge_id, code)

    _run(integration_settings, scenario)


def test_concurrent_wrong_codes_each_spend_exactly_one_attempt(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(
        service: AuthPhoneChallengeService, redis: Redis, sms: SmsProviderSpy
    ) -> None:
        user_id = await _user(integration_session_maker)
        async with integration_session_maker() as session:
            challenge = await service.send_code(session, user_id)
        code = _code(sms)
        wrong = "000000" if code != "000000" else "111111"

        async def attempt() -> bool:
            async with integration_session_maker() as session:
                return await service.verify(session, challenge.challenge_id, wrong)

        assert await asyncio.gather(*(attempt() for _ in range(3))) == [False] * 3
        raw = await redis.get(f"auth:phone_challenge:{challenge.challenge_id}")
        assert raw is not None and json.loads(raw)["attempts_left"] == 2

    _run(integration_settings, scenario)


def test_two_concurrent_right_codes_redeem_the_challenge_once(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(
        service: AuthPhoneChallengeService, redis: Redis, sms: SmsProviderSpy
    ) -> None:
        user_id = await _user(integration_session_maker)
        async with integration_session_maker() as session:
            challenge = await service.send_code(session, user_id)
        code = _code(sms)

        async def attempt() -> bool | None:
            async with integration_session_maker() as session:
                try:
                    return await service.verify(session, challenge.challenge_id, code)
                except PhoneChallengeExpired:
                    return None

        results = await asyncio.gather(attempt(), attempt())
        assert sorted(results, key=str) == [None, True]

    _run(integration_settings, scenario)


def test_a_challenge_older_than_30_minutes_is_expired(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(
        service: AuthPhoneChallengeService, redis: Redis, sms: SmsProviderSpy
    ) -> None:
        user_id = await _user(integration_session_maker)
        async with integration_session_maker() as session:
            challenge = await service.send_code(session, user_id)
            key = f"auth:phone_challenge:{challenge.challenge_id}"
            stored = json.loads(await redis.get(key))  # type: ignore[arg-type]
            stored["sent_at"] = (datetime.now(UTC) - timedelta(minutes=31)).isoformat()
            await redis.set(key, json.dumps(stored), ex=600)
            with pytest.raises(PhoneChallengeExpired):
                await service.verify(session, challenge.challenge_id, _code(sms))
            assert await redis.get(key) is None

    _run(integration_settings, scenario)


def test_send_refuses_an_account_without_a_phone_and_an_unknown_challenge_is_expired(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(
        service: AuthPhoneChallengeService, redis: Redis, sms: SmsProviderSpy
    ) -> None:
        user_id = await _user(integration_session_maker, phone=None)
        async with integration_session_maker() as session:
            with pytest.raises(PhoneChallengeNoPhone):
                await service.send_code(session, user_id)
            with pytest.raises(PhoneChallengeExpired):
                await service.verify(session, uuid4(), "123456")
        assert sms.messages == []

    _run(integration_settings, scenario)


def test_a_provider_failure_leaves_no_challenge(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(
        service: AuthPhoneChallengeService, redis: Redis, sms: SmsProviderSpy
    ) -> None:
        user_id = await _user(integration_session_maker)
        before = {key async for key in redis.scan_iter("auth:phone_challenge:*")}
        async with integration_session_maker() as session:
            with pytest.raises(PhoneChallengeDeliveryFailed):
                await service.send_code(session, user_id)
        after = {key async for key in redis.scan_iter("auth:phone_challenge:*")}
        assert after == before

    _run(
        integration_settings,
        scenario,
        sms=SmsProviderSpy(error=DependencyUnavailableError("sms")),
    )


def test_the_service_never_commits_or_writes_rows(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(
        service: AuthPhoneChallengeService, redis: Redis, sms: SmsProviderSpy
    ) -> None:
        user_id = await _user(integration_session_maker)
        async with integration_session_maker() as session:
            challenge = await service.send_code(session, user_id)
            await service.verify(session, challenge.challenge_id, "000000")
            # Nothing was flushed or committed by the port; a rollback changes nothing.
            assert not session.new and not session.dirty and not session.deleted
            await session.rollback()
        async with integration_session_maker() as session:
            assert await SqlAlchemyAuthRepository(session).get_phone(user_id) is not None

    _run(integration_settings, scenario)
