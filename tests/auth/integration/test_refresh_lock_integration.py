"""The refresh row lock on PostgreSQL: a refresh waiting on a rotation is handled as a reuse."""

import asyncio
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.authorization.redis_store import RedisAccessStateStore
from app.core.database import SqlAlchemyUnitOfWork
from app.core.dependencies import build_event_registry
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.auth.application.use_cases.refresh_token import RefreshTokenUseCase
from app.modules.auth.domain.exceptions import RefreshTokenInvalidError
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
from app.modules.users.infrastructure.integrations.static_legal_document_version_reader import (
    StaticLegalDocumentVersionReader,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from app.modules.users.public.account_reader import UsersAccountReader
from app.modules.users.public.consent_status_reader import UsersConsentStatusReader
from tests.integration_helpers import app_profile_fields

pytestmark = pytest.mark.integration


def _sha256(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _seed(session_maker: async_sessionmaker[AsyncSession], refresh_token: str) -> UUID:
    user_id, session_id, now = uuid4(), uuid4(), datetime.now(UTC)
    async with session_maker() as session:
        session.add(
            UserModel(
                **app_profile_fields(),
                id=user_id,
                email=f"{user_id.hex}@seed.invalid",
                role="user",
                status="active",
                authorization_version=1,
                is_verified=True,
                created_at=now,
            )
        )
        session.add(
            AuthSessionModel(
                id=session_id,
                user_id=user_id,
                kind="app",
                platform="ios",
                scope="full",
                device_label="iPhone 15",
                app_version="1.0.0",
                refresh_token_hash=_sha256(refresh_token),
                created_at=now,
                last_active_at=now,
                expires_at=now + timedelta(days=30),
            )
        )
        await session.commit()
    return session_id


def test_refresh_blocked_by_a_concurrent_rotation_revokes_the_session_as_reuse(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    refresh_token = secrets.token_urlsafe(32)

    async def scenario() -> None:
        session_id = await _seed(integration_session_maker, refresh_token)
        redis = Redis.from_url(integration_settings.redis_url, decode_responses=False)
        events = build_event_registry()
        try:
            async with integration_session_maker() as first, integration_session_maker() as second:
                # The first refresh holds the row lock and rotates the token.
                holder = SqlAlchemyAuthRepository(first)
                locked = await holder.get_session_by_refresh_hash_for_update(_sha256(refresh_token))
                assert locked is not None
                use_case = RefreshTokenUseCase(
                    SqlAlchemyAuthRepository(second),
                    UsersAccountReader(second),
                    UsersConsentStatusReader(second, StaticLegalDocumentVersionReader()),
                    OutboxStore(second, events),
                    JwtAccessTokenSigner(
                        secret=integration_settings.jwt_secret_key,
                        algorithm=integration_settings.jwt_algorithm,
                        access_expire_minutes=15,
                    ),
                    OpaqueRefreshTokenGenerator(),
                    RedisAccessStateStore(redis, ttl_seconds=60),
                    SqlAlchemyUnitOfWork(second),
                    refresh_expire_days=30,
                )
                waiting = asyncio.create_task(use_case.execute(refresh_token))
                await asyncio.sleep(0.3)
                assert not waiting.done(), "the second refresh must wait on the row lock"
                now = datetime.now(UTC)
                await holder.rotate_refresh_token(
                    session_id,
                    refresh_token_hash=_sha256(secrets.token_urlsafe(32)),
                    previous_refresh_token_hash=_sha256(refresh_token),
                    scope="full",
                    expires_at=now + timedelta(days=30),
                    last_active_at=now,
                )
                await first.commit()

                with pytest.raises(RefreshTokenInvalidError):
                    await waiting
        finally:
            await redis.aclose()

        async with integration_session_maker() as session:
            row = await session.get(AuthSessionModel, session_id)
            assert row is not None
            assert row.revoke_reason == "token_reuse"
            result = await session.execute(
                select(OutboxEventModel).where(OutboxEventModel.name == "auth.session.revoked")
            )
            (event,) = result.scalars().all()
            assert event.aggregate_id == session_id

    asyncio.run(scenario())
