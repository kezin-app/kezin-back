"""`RegistrationIdentityService` on PostgreSQL and Redis, on a caller-owned session (story 2-5;
`_ports.md` rule 7)."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.identity import (
    IdentityAlreadyBound,
    PendingIdentity,
    RegistrationTokenInvalid,
)
from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.common.rate_limit.hashing import IdentifierHasher
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.domain.rules.registration import PendingRegistration
from app.modules.auth.infrastructure.integrations.opaque_registration_token_generator import (
    OpaqueRegistrationTokenGenerator,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import AuthIdentityModel
from app.modules.auth.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAuthRepository,
)
from app.modules.auth.infrastructure.redis._registration_entries import registration_key
from app.modules.auth.infrastructure.redis.redis_registration_token_store import (
    RedisRegistrationTokenStore,
)
from app.modules.auth.public.registration_identity_service import (
    AuthRegistrationIdentityService,
)

pytestmark = pytest.mark.integration

PHONE = "+77010000042"
TOKENS = OpaqueRegistrationTokenGenerator()


class Harness:
    def __init__(self, settings: Any, redis: Redis) -> None:
        self.redis = redis
        self.store = RedisRegistrationTokenStore(redis)
        self.identifiers = IdentifierHasher(settings.auth_identifier_hmac_key)
        self.service = AuthRegistrationIdentityService(
            repository_for=SqlAlchemyAuthRepository,
            tokens=self.store,
            token_generator=TOKENS,
            identifiers=self.identifiers,
        )

    async def issue(
        self,
        *,
        provider: AuthIdentityProvider = AuthIdentityProvider.PHONE,
        subject: str = PHONE,
        email: str | None = None,
    ) -> str:
        now = datetime.now(UTC)
        token = TOKENS.generate()
        await self.store.save(
            TOKENS.hash(token),
            PendingRegistration(
                provider=provider,
                subject=subject,
                phone=subject if provider is AuthIdentityProvider.PHONE else None,
                email=email,
                verified_at=now,
            ),
            now=now,
        )
        return token


def _run(
    settings: Any,
    scenario: Callable[[Harness], Awaitable[None]],
) -> None:
    async def runner() -> None:
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        try:
            await scenario(Harness(settings, redis))
        finally:
            await redis.aclose()

    asyncio.run(runner())


async def _identities(session_maker: async_sessionmaker[AsyncSession]) -> list[AuthIdentityModel]:
    async with session_maker() as session:
        result = await session.execute(select(AuthIdentityModel))
        return list(result.scalars().all())


def test_a_token_is_redeemed_once(
    integration_settings: Any, integration_session_maker: Any
) -> None:
    async def scenario(harness: Harness) -> None:
        token = await harness.issue()
        async with integration_session_maker() as session:
            identity = await harness.service.consume_registration_token(session, token)
            with pytest.raises(RegistrationTokenInvalid):
                await harness.service.consume_registration_token(session, token)

        assert identity.provider == "phone"
        assert identity.phone_e164 == PHONE
        assert identity.email is None
        assert identity.identity_hash == harness.identifiers.digest(PHONE)
        assert not await harness.redis.exists(registration_key(TOKENS.hash(token)))

    _run(integration_settings, scenario)


@pytest.mark.parametrize("token", ["", "synthetic-unknown-registration-token-0000000"])
def test_an_unknown_token_is_invalid(
    integration_settings: Any, integration_session_maker: Any, token: str
) -> None:
    async def scenario(harness: Harness) -> None:
        async with integration_session_maker() as session:
            with pytest.raises(RegistrationTokenInvalid):
                await harness.service.consume_registration_token(session, token)

    _run(integration_settings, scenario)


def test_a_provider_identity_hashes_provider_and_subject(
    integration_settings: Any, integration_session_maker: Any
) -> None:
    async def scenario(harness: Harness) -> None:
        token = await harness.issue(
            provider=AuthIdentityProvider.GOOGLE, subject="google-sub-1", email="a@example.com"
        )
        async with integration_session_maker() as session:
            identity = await harness.service.consume_registration_token(session, token)

        assert identity.provider == "google"
        assert identity.phone_e164 is None
        assert identity.email == "a@example.com"
        assert identity.identity_hash == harness.identifiers.digest("google:google-sub-1")

    _run(integration_settings, scenario)


def test_a_redeemed_token_stays_spent_when_the_caller_rolls_back(
    integration_settings: Any, integration_session_maker: Any
) -> None:
    async def scenario(harness: Harness) -> None:
        token = await harness.issue()
        async with integration_session_maker() as session:
            identity = await harness.service.consume_registration_token(session, token)
            await harness.service.bind_identity(session, uuid4(), identity)
            await session.rollback()

        assert await _identities(integration_session_maker) == []
        async with integration_session_maker() as session:
            with pytest.raises(RegistrationTokenInvalid):
                await harness.service.consume_registration_token(session, token)

    _run(integration_settings, scenario)


def test_bind_writes_the_identity_only_when_the_caller_commits(
    integration_settings: Any, integration_session_maker: Any
) -> None:
    async def scenario(harness: Harness) -> None:
        user_id = uuid4()
        before = datetime.now(UTC)
        token = await harness.issue()
        async with integration_session_maker() as session:
            identity = await harness.service.consume_registration_token(session, token)
            await harness.service.bind_identity(session, user_id, identity)
            assert await _identities(integration_session_maker) == []
            await session.commit()

        (row,) = await _identities(integration_session_maker)
        assert (row.user_id, row.provider, row.subject, row.email) == (
            user_id,
            "phone",
            PHONE,
            None,
        )
        assert before - timedelta(seconds=1) <= row.verified_at <= datetime.now(UTC)

    _run(integration_settings, scenario)


def test_a_bound_identity_raises_and_leaves_the_caller_transaction_usable(
    integration_settings: Any, integration_session_maker: Any
) -> None:
    async def scenario(harness: Harness) -> None:
        owner = uuid4()
        first, second = await harness.issue(), await harness.issue()
        async with integration_session_maker() as session:
            identity = await harness.service.consume_registration_token(session, first)
            await harness.service.bind_identity(session, owner, identity)
            await session.commit()

        async with integration_session_maker() as session:
            identity = await harness.service.consume_registration_token(session, second)
            with pytest.raises(IdentityAlreadyBound):
                await harness.service.bind_identity(session, uuid4(), identity)
            assert (await session.execute(text("SELECT 1"))).scalar_one() == 1
            await session.rollback()

        (row,) = await _identities(integration_session_maker)
        assert row.user_id == owner

    _run(integration_settings, scenario)


def test_two_concurrent_binds_of_one_phone_bind_it_once(
    integration_settings: Any, integration_session_maker: Any
) -> None:
    async def scenario(harness: Harness) -> None:
        first_user, second_user = uuid4(), uuid4()
        first_token, second_token = await harness.issue(), await harness.issue()
        async with (
            integration_session_maker() as first,
            integration_session_maker() as second,
        ):
            first_identity = await harness.service.consume_registration_token(first, first_token)
            second_identity = await harness.service.consume_registration_token(second, second_token)
            await harness.service.bind_identity(first, first_user, first_identity)
            # The second insert waits on the unique key until the first transaction ends.
            waiting = asyncio.create_task(
                harness.service.bind_identity(second, second_user, second_identity)
            )
            await asyncio.sleep(0.2)
            assert not waiting.done()
            await first.commit()
            with pytest.raises(IdentityAlreadyBound):
                await waiting
            await second.rollback()

        rows = await _identities(integration_session_maker)
        assert [(row.user_id, row.subject) for row in rows] == [(first_user, PHONE)]

    _run(integration_settings, scenario)


def test_bind_refuses_an_identity_that_no_token_redeemed(
    integration_settings: Any, integration_session_maker: Any
) -> None:
    async def scenario(harness: Harness) -> None:
        forged = PendingIdentity(
            provider="phone", identity_hash="0" * 64, phone_e164=PHONE, email=None
        )
        async with integration_session_maker() as session:
            with pytest.raises(TypeError):
                await harness.service.bind_identity(session, uuid4(), forged)

        assert await _identities(integration_session_maker) == []

    _run(integration_settings, scenario)


def test_the_stored_token_expires_after_thirty_minutes(
    integration_settings: Any, integration_session_maker: Any
) -> None:
    async def scenario(harness: Harness) -> None:
        token = await harness.issue()

        ttl = await harness.redis.pttl(registration_key(TOKENS.hash(token)))

        assert 1_799_000 < ttl <= 1_800_000

    _run(integration_settings, scenario)


def test_a_malformed_stored_entry_is_a_dependency_failure(
    integration_settings: Any, integration_session_maker: Any
) -> None:
    async def scenario(harness: Harness) -> None:
        token_hash = TOKENS.hash("synthetic-malformed-registration-token-000000")
        await harness.redis.set(registration_key(token_hash), b"{not json", px=60_000)

        with pytest.raises(InvalidDependencyStateError):
            await harness.store.take(token_hash)

        assert not await harness.redis.exists(registration_key(token_hash))

    _run(integration_settings, scenario)


def test_an_unreachable_redis_is_a_dependency_failure_for_save_and_take() -> None:
    async def scenario() -> None:
        broken = Redis.from_url("redis://127.0.0.1:9/0", socket_connect_timeout=0.2)
        store = RedisRegistrationTokenStore(broken)
        now = datetime.now(UTC)
        registration = PendingRegistration(
            provider=AuthIdentityProvider.PHONE,
            subject=PHONE,
            phone=PHONE,
            email=None,
            verified_at=now,
        )
        try:
            with pytest.raises(DependencyUnavailableError):
                await store.save(TOKENS.hash("synthetic-token"), registration, now=now)
            with pytest.raises(DependencyUnavailableError):
                await store.take(TOKENS.hash("synthetic-token"))
        finally:
            await broken.aclose()

    asyncio.run(scenario())
