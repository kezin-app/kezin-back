"""`SessionService` on PostgreSQL and Redis: rows, outbox events and the caller's transaction."""

import asyncio
import hashlib
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.authorization.redis_store import (
    REVOKED_SESSION_TOMBSTONE,
    RedisAccessStateStore,
    session_state_key,
)
from app.common.contracts.sessions import SessionDevice
from app.core.dependencies import build_event_registry
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.auth.infrastructure.integrations.jwt_access_token_signer import (
    JwtAccessTokenSigner,
)
from app.modules.auth.infrastructure.integrations.opaque_refresh_token_generator import (
    OpaqueRefreshTokenGenerator,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import AuthSessionModel
from app.modules.auth.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAuthRepository,
)
from app.modules.auth.public.session_service import AuthSessionService
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from app.modules.users.public.account_reader import InterimAccountReader
from tests.integration_helpers import app_profile_fields

pytestmark = pytest.mark.integration

DEVICE = SessionDevice(platform="ios", device_label="iPhone 15", app_version="1.0.0")


def _run[T](
    settings: Any,
    session_maker: async_sessionmaker[AsyncSession],
    scenario: Callable[[AuthSessionService, Redis], Awaitable[T]],
) -> T:
    async def runner() -> T:
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        events = build_event_registry()
        service = AuthSessionService(
            repository_for=SqlAlchemyAuthRepository,
            account_reader_for=InterimAccountReader,
            outbox_for=lambda session: OutboxStore(session, events),
            tokens=JwtAccessTokenSigner(
                secret=settings.jwt_secret_key,
                algorithm=settings.jwt_algorithm,
                access_expire_minutes=settings.access_token_expire_minutes,
            ),
            refresh_tokens=OpaqueRefreshTokenGenerator(),
            access_state=RedisAccessStateStore(redis, ttl_seconds=60),
            refresh_expire_days=30,
        )
        try:
            return await scenario(service, redis)
        finally:
            await redis.aclose()

    return asyncio.run(runner())


async def _seed_user(
    session_maker: async_sessionmaker[AsyncSession], *, status: str = "active"
) -> UUID:
    user_id = uuid4()
    async with session_maker() as session:
        session.add(
            UserModel(
                **app_profile_fields(),
                id=user_id,
                email=f"{user_id.hex}@seed.invalid",
                role="user",
                status=status,
                authorization_version=1,
                is_verified=True,
                created_at=datetime.now(UTC),
            )
        )
        await session.commit()
    return user_id


async def _sessions(session_maker: async_sessionmaker[AsyncSession], user_id: UUID) -> list:
    async with session_maker() as session:
        result = await session.execute(
            select(AuthSessionModel)
            .where(AuthSessionModel.user_id == user_id)
            .order_by(AuthSessionModel.id)
        )
        return list(result.scalars().all())


async def _events(session_maker: async_sessionmaker[AsyncSession], name: str) -> list:
    async with session_maker() as session:
        result = await session.execute(
            select(OutboxEventModel)
            .where(OutboxEventModel.name == name)
            .order_by(OutboxEventModel.aggregate_id)
        )
        return list(result.scalars().all())


@pytest.mark.parametrize(
    ("status", "scope"), [("active", "full"), ("banned", "account_restricted")]
)
def test_issue_session_writes_the_row_and_the_created_event_on_commit(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
    status: str,
    scope: str,
) -> None:
    async def scenario(service: AuthSessionService, redis: Redis) -> None:
        user_id = await _seed_user(integration_session_maker, status=status)
        async with integration_session_maker() as session:
            issued = await service.issue_session(session, user_id, DEVICE)
            await session.commit()

        (row,) = await _sessions(integration_session_maker, user_id)
        assert issued.session_scope == scope
        assert row.scope == scope
        assert row.kind == "app"
        assert row.platform == "ios"
        assert row.device_label == "iPhone 15"
        assert row.refresh_token_hash == hashlib.sha256(issued.refresh_token.encode()).hexdigest()
        claims = jwt.decode(
            issued.access_token,
            integration_settings.jwt_secret_key,
            algorithms=[integration_settings.jwt_algorithm],
        )
        assert set(claims) == {"sub", "sid", "kind", "role", "scope", "ver", "iat", "exp"}
        assert claims["sid"] == str(row.id)
        (event,) = await _events(integration_session_maker, "auth.session.created")
        assert event.aggregate_type == "session"
        assert event.aggregate_id == row.id
        assert event.payload == {
            "user_id": str(user_id),
            "session_id": str(row.id),
            "kind": "app",
            "platform": "ios",
            "scope": scope,
            "created_at": event.payload["created_at"],
        }

    _run(integration_settings, integration_session_maker, scenario)


def test_issue_session_in_a_rolled_back_transaction_leaves_nothing(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    async def scenario(service: AuthSessionService, redis: Redis) -> None:
        user_id = await _seed_user(integration_session_maker)
        async with integration_session_maker() as session:
            await service.issue_session(session, user_id, DEVICE)
            await session.rollback()

        assert await _sessions(integration_session_maker, user_id) == []
        assert await _events(integration_session_maker, "auth.session.created") == []

    _run(integration_settings, integration_session_maker, scenario)


def test_revoke_all_sessions_revokes_in_ascending_order_with_one_event_each(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    async def scenario(service: AuthSessionService, redis: Redis) -> None:
        user_id = await _seed_user(integration_session_maker)
        other_user_id = await _seed_user(integration_session_maker)
        async with integration_session_maker() as session:
            for _ in range(3):
                await service.issue_session(session, user_id, DEVICE)
            await service.issue_session(session, other_user_id, DEVICE)
            await session.commit()
        rows = await _sessions(integration_session_maker, user_id)
        for row in rows:
            await redis.set(session_state_key(row.id), b"cached")

        async with integration_session_maker() as session:
            count = await service.revoke_all_sessions(session, user_id, "account_status")
            await session.commit()

        assert count == 3
        revoked = await _sessions(integration_session_maker, user_id)
        assert all(row.revoke_reason == "account_status" for row in revoked)
        assert all(row.revoked_at is not None for row in revoked)
        (other,) = await _sessions(integration_session_maker, other_user_id)
        assert other.revoked_at is None
        events = await _events(integration_session_maker, "auth.session.revoked")
        assert [event.aggregate_id for event in events] == [row.id for row in rows]
        assert {event.payload["reason"] for event in events} == {"account_status"}
        assert all(event.payload["user_id"] == str(user_id) for event in events)
        assert all(event.payload["revoked_by_session_id"] is None for event in events)
        for row in rows:
            assert await redis.get(session_state_key(row.id)) == REVOKED_SESSION_TOMBSTONE.encode()

        async with integration_session_maker() as session:
            assert await service.revoke_all_sessions(session, user_id, "account_status") == 0
            assert await service.revoke_all_sessions(session, uuid4(), "account_linked") == 0
            await session.commit()

    _run(integration_settings, integration_session_maker, scenario)


def test_revoke_all_sessions_in_a_rolled_back_transaction_revokes_nothing(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    async def scenario(service: AuthSessionService, redis: Redis) -> None:
        user_id = await _seed_user(integration_session_maker)
        async with integration_session_maker() as session:
            await service.issue_session(session, user_id, DEVICE)
            await service.issue_session(session, user_id, DEVICE)
            await session.commit()

        async with integration_session_maker() as session:
            assert await service.revoke_all_sessions(session, user_id, "account_linked") == 2
            await session.rollback()

        rows = await _sessions(integration_session_maker, user_id)
        assert [row.revoked_at for row in rows] == [None, None]
        assert await _events(integration_session_maker, "auth.session.revoked") == []

    _run(integration_settings, integration_session_maker, scenario)
