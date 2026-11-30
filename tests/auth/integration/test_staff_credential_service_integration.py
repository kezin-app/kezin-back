"""`StaffCredentialService`, `StaffCredentialReader` and the setup-token job on PostgreSQL and
Redis: rows, outbox events, tombstones, the caller's transaction (admin foundation story 13-2)."""

import asyncio
import hashlib
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.authorization.redis_store import RedisAccessStateStore
from app.common.contracts.staff_credentials import StaffCredentialsNotFound, StaffEmailTaken
from app.core.dependencies import build_event_registry, build_module_jobs
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.auth.application.jobs import EXPIRE_STAFF_SETUP_TOKENS_JOB_NAME
from app.modules.auth.infrastructure.integrations.opaque_setup_token_generator import (
    OpaqueSetupTokenGenerator,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import (
    AuthSessionModel,
    AuthStaffCredentialModel,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAuthRepository,
)
from app.modules.auth.public.staff_credential_reader import AuthStaffCredentialReader
from app.modules.auth.public.staff_credential_service import AuthStaffCredentialService
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.integration_helpers import app_profile_fields
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration


def _run[T](
    settings: Any,
    scenario: Callable[[AuthStaffCredentialService, Redis], Awaitable[T]],
) -> T:
    async def runner() -> T:
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        events = build_event_registry()
        service = AuthStaffCredentialService(
            repository_for=SqlAlchemyAuthRepository,
            outbox_for=lambda session: OutboxStore(session, events),
            access_state=RedisAccessStateStore(redis, ttl_seconds=60),
            setup_tokens=OpaqueSetupTokenGenerator(),
        )
        try:
            return await scenario(service, redis)
        finally:
            await redis.aclose()

    return asyncio.run(runner())


async def _staff_user(maker: async_sessionmaker[AsyncSession], role: str = "moderator") -> UUID:
    user_id = uuid4()
    async with maker() as session:
        session.add(
            UserModel(
                **app_profile_fields(),
                id=user_id,
                role=role,
                status="active",
                authorization_version=1,
                created_at=datetime.now(UTC),
            )
        )
        await session.commit()
    return user_id


async def _credentials(
    maker: async_sessionmaker[AsyncSession], user_id: UUID
) -> AuthStaffCredentialModel | None:
    async with maker() as session:
        return await session.get(AuthStaffCredentialModel, user_id)


async def _add_sessions(
    maker: async_sessionmaker[AsyncSession], user_id: UUID, count: int
) -> list[UUID]:
    ids = []
    now = datetime.now(UTC)
    async with maker() as session:
        for _ in range(count):
            session_id = uuid4()
            ids.append(session_id)
            session.add(
                AuthSessionModel(
                    id=session_id,
                    user_id=user_id,
                    kind="staff",
                    platform="web",
                    scope="full",
                    refresh_token_hash=uuid4().hex * 2,
                    last_active_at=now,
                    expires_at=now + timedelta(minutes=30),
                )
            )
        await session.commit()
    return ids


async def _revoked(maker: async_sessionmaker[AsyncSession], user_id: UUID) -> list[Any]:
    async with maker() as session:
        result = await session.execute(
            select(AuthSessionModel)
            .where(AuthSessionModel.user_id == user_id, AuthSessionModel.revoked_at.is_not(None))
            .order_by(AuthSessionModel.id)
        )
        return list(result.scalars())


async def _revoked_events(maker: async_sessionmaker[AsyncSession]) -> int:
    async with maker() as session:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(OutboxEventModel)
                .where(OutboxEventModel.name == "auth.session.revoked")
            )
            or 0
        )


def test_create_writes_the_row_with_only_the_token_hash_on_commit(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(service: AuthStaffCredentialService, redis: Redis) -> None:
        user_id = await _staff_user(integration_session_maker)
        async with integration_session_maker() as session:
            invite = await service.create_credentials(session, user_id, " New@Example.com ", True)
            await session.commit()

        row = await _credentials(integration_session_maker, user_id)
        assert row is not None
        assert row.email == "new@example.com"
        assert row.is_emergency is True and row.password_hash is None
        assert row.setup_token_hash == hashlib.sha256(invite.setup_token.encode()).hexdigest()
        assert row.setup_token_expires_at is not None
        assert abs(row.setup_token_expires_at - invite.expires_at) < timedelta(seconds=1)
        assert timedelta(hours=71) < invite.expires_at - datetime.now(UTC) <= timedelta(hours=72)

    _run(integration_settings, scenario)


def test_create_is_rolled_back_with_the_callers_transaction(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(service: AuthStaffCredentialService, redis: Redis) -> None:
        user_id = await _staff_user(integration_session_maker)
        async with integration_session_maker() as session:
            await service.create_credentials(session, user_id, "rolled@example.com", False)
            await session.rollback()

        assert await _credentials(integration_session_maker, user_id) is None
        async with integration_session_maker() as session:
            await service.create_credentials(session, user_id, "rolled@example.com", False)
            await session.commit()
        assert await _credentials(integration_session_maker, user_id) is not None

    _run(integration_settings, scenario)


def test_a_taken_email_or_account_raises_and_leaves_the_transaction_usable(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(service: AuthStaffCredentialService, redis: Redis) -> None:
        first = await _staff_user(integration_session_maker)
        second = await _staff_user(integration_session_maker)
        async with integration_session_maker() as session:
            await service.create_credentials(session, first, "one@example.com", False)
            await session.commit()

        async with integration_session_maker() as session:
            with pytest.raises(StaffEmailTaken):
                await service.create_credentials(session, second, "ONE@example.com", False)
            with pytest.raises(StaffEmailTaken):
                await service.create_credentials(session, first, "other@example.com", False)
            # The transaction is still usable and nothing was written.
            await service.create_credentials(session, second, "two@example.com", False)
            await session.commit()

        assert (await _credentials(integration_session_maker, second)).email == "two@example.com"  # type: ignore[union-attr]
        assert (await _credentials(integration_session_maker, first)).email == "one@example.com"  # type: ignore[union-attr]

    _run(integration_settings, scenario)


def test_concurrent_creates_of_one_email_let_exactly_one_win(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(service: AuthStaffCredentialService, redis: Redis) -> None:
        users = [await _staff_user(integration_session_maker) for _ in range(2)]

        async def attempt(user_id: UUID) -> bool:
            async with integration_session_maker() as session:
                try:
                    await service.create_credentials(session, user_id, "race@example.com", False)
                except StaffEmailTaken:
                    return False
                await session.commit()
                return True

        results = await asyncio.gather(*(attempt(user_id) for user_id in users))
        assert sorted(results) == [False, True]

    _run(integration_settings, scenario)


def test_reissue_voids_the_password_and_sessions_and_rolls_back_as_one(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(service: AuthStaffCredentialService, redis: Redis) -> None:
        user_id = await _staff_user(integration_session_maker)
        async with integration_session_maker() as session:
            old = await service.create_credentials(session, user_id, "back@example.com", False)
            await session.commit()
        async with integration_session_maker() as session:
            row = await session.get(AuthStaffCredentialModel, user_id)
            assert row is not None
            row.password_hash = "$2b$12$synthetic"
            row.password_set_at = datetime.now(UTC)
            row.failed_attempts = 3
            row.locked_until = datetime.now(UTC) + timedelta(minutes=10)
            await session.commit()
        session_ids = await _add_sessions(integration_session_maker, user_id, 2)

        async with integration_session_maker() as session:
            await service.reissue_setup_link(session, user_id)
            await session.rollback()
        row = await _credentials(integration_session_maker, user_id)
        assert row is not None and row.password_hash is not None and row.failed_attempts == 3
        assert row.setup_token_hash == hashlib.sha256(old.setup_token.encode()).hexdigest()
        assert await _revoked(integration_session_maker, user_id) == []
        assert await _revoked_events(integration_session_maker) == 0

        async with integration_session_maker() as session:
            invite = await service.reissue_setup_link(session, user_id)
            await session.commit()
        row = await _credentials(integration_session_maker, user_id)
        assert row is not None
        assert row.password_hash is None and row.password_set_at is None
        assert row.failed_attempts == 0 and row.locked_until is None
        assert row.setup_token_hash == hashlib.sha256(invite.setup_token.encode()).hexdigest()
        revoked = await _revoked(integration_session_maker, user_id)
        assert [s.id for s in revoked] == sorted(session_ids)
        assert {s.revoke_reason for s in revoked} == {"account_status"}
        assert await _revoked_events(integration_session_maker) == 2

    _run(integration_settings, scenario)


def test_revoke_staff_sessions_counts_writes_tombstones_and_rolls_back(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(service: AuthStaffCredentialService, redis: Redis) -> None:
        user_id = await _staff_user(integration_session_maker)
        async with integration_session_maker() as session:
            await service.create_credentials(session, user_id, "rev@example.com", False)
            await session.commit()
        await _add_sessions(integration_session_maker, user_id, 3)

        async with integration_session_maker() as session:
            assert await service.revoke_staff_sessions(session, user_id) == 3
            await session.rollback()
        assert await _revoked(integration_session_maker, user_id) == []
        assert await _revoked_events(integration_session_maker) == 0

        async with integration_session_maker() as session:
            assert await service.revoke_staff_sessions(session, user_id) == 3
            await session.commit()
        async with integration_session_maker() as session:
            assert await service.revoke_staff_sessions(session, user_id) == 0
        assert len(await _revoked(integration_session_maker, user_id)) == 3
        assert await _revoked_events(integration_session_maker) == 3

        with pytest.raises(StaffCredentialsNotFound):
            async with integration_session_maker() as session:
                await service.revoke_staff_sessions(session, uuid4())

    _run(integration_settings, scenario)


def test_disable_and_enable_roll_back_with_the_caller(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(service: AuthStaffCredentialService, redis: Redis) -> None:
        user_id = await _staff_user(integration_session_maker)
        async with integration_session_maker() as session:
            await service.create_credentials(session, user_id, "dis@example.com", False)
            await session.commit()
        await _add_sessions(integration_session_maker, user_id, 1)

        async with integration_session_maker() as session:
            await service.disable(session, user_id)
            await session.rollback()
        row = await _credentials(integration_session_maker, user_id)
        assert row is not None and row.disabled_at is None
        assert await _revoked(integration_session_maker, user_id) == []

        async with integration_session_maker() as session:
            await service.disable(session, user_id)
            await session.commit()
        row = await _credentials(integration_session_maker, user_id)
        assert row is not None and row.disabled_at is not None
        assert len(await _revoked(integration_session_maker, user_id)) == 1

        async with integration_session_maker() as session:
            await service.enable(session, user_id)
            await session.rollback()
        row = await _credentials(integration_session_maker, user_id)
        assert row is not None and row.disabled_at is not None

        async with integration_session_maker() as session:
            await service.enable(session, user_id)
            await session.commit()
        row = await _credentials(integration_session_maker, user_id)
        assert row is not None and row.disabled_at is None

        for action in (service.disable, service.enable, service.reissue_setup_link):
            async with integration_session_maker() as session:
                with pytest.raises(StaffCredentialsNotFound):
                    await action(session, uuid4())

    _run(integration_settings, scenario)


def test_the_reader_derives_each_state_from_the_real_rows(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(service: AuthStaffCredentialService, redis: Redis) -> None:
        ids = {
            name: await _staff_user(integration_session_maker)
            for name in ("invited", "active", "locked", "disabled")
        }
        plain = await _staff_user(integration_session_maker)
        now = datetime.now(UTC)
        async with integration_session_maker() as session:
            for name, user_id in ids.items():
                await service.create_credentials(session, user_id, f"{name}@example.com", False)
            await session.flush()
            for name, user_id in ids.items():
                row = await session.get(AuthStaffCredentialModel, user_id)
                assert row is not None
                if name != "invited":
                    row.password_hash = "$2b$12$synthetic"
                if name == "active":
                    row.last_sign_in_at = now
                if name == "locked":
                    row.locked_until = now + timedelta(minutes=5)
                if name == "disabled":
                    row.disabled_at = now
            await session.commit()

        async with integration_session_maker() as session:
            reader = AuthStaffCredentialReader(SqlAlchemyAuthRepository(session))
            states = await reader.get_staff_accounts([*ids.values(), plain])

        assert {name: states[user_id].account_state for name, user_id in ids.items()} == {
            name: name for name in ids
        }
        assert plain not in states
        assert states[ids["active"]].email == "active@example.com"
        assert states[ids["active"]].last_sign_in_at is not None

    _run(integration_settings, scenario)


def test_the_expiry_job_clears_expired_links_through_the_real_worker(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario() -> None:
        expired, live = (
            await _staff_user(integration_session_maker),
            await _staff_user(integration_session_maker),
        )
        now = datetime.now(UTC)
        async with integration_session_maker() as session:
            session.add_all(
                [
                    AuthStaffCredentialModel(
                        user_id=expired,
                        email="old@example.com",
                        setup_token_hash="a" * 64,
                        setup_token_expires_at=now - timedelta(hours=1),
                    ),
                    AuthStaffCredentialModel(
                        user_id=live,
                        email="new@example.com",
                        setup_token_hash="b" * 64,
                        setup_token_expires_at=now + timedelta(hours=1),
                    ),
                ]
            )
            await session.commit()

        async with OutboxHarness(
            integration_settings,
            events=build_event_registry(),
            subscribers=(),
            jobs=build_module_jobs(),
        ) as harness:
            await harness.request_job(EXPIRE_STAFF_SETUP_TOKENS_JOB_NAME)
            await harness.run_until_idle()

        old_row = await _credentials(integration_session_maker, expired)
        new_row = await _credentials(integration_session_maker, live)
        assert old_row is not None and new_row is not None
        assert (old_row.setup_token_hash, old_row.setup_token_expires_at) == (None, None)
        assert new_row.setup_token_hash == "b" * 64

    asyncio.run(scenario())
