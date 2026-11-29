"""`apply_account_hold` on PostgreSQL and Redis: holds, the derived columns, the session
revocation, the outbox and the authorization version after the commit (AD-10; retro X5, X6)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.authorization.redis_store import RedisAccessStateStore, user_version_key
from app.core.database import SqlAlchemyUnitOfWork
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
from app.modules.users.application.operations.apply_account_hold_operation import (
    apply_account_hold,
)
from app.modules.users.domain.entities import AccountStatusChange, HoldRelease, NewAccountHold
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AccountHoldSource,
    HoldReleaseCause,
    StatusChangeCause,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_account_hold_repository import (
    SqlAlchemyAccountHoldRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAccountHoldModel,
    UserModel,
)
from app.modules.users.public.account_reader import UsersAccountReader
from tests.integration_helpers import INTEGRATION_DEVICE, app_profile_fields

pytestmark = pytest.mark.integration

OPERATION_LOGGER = "app.common.after_commit"


class FailingRedisVersionStore(RedisAccessStateStore):
    async def set_authorization_version(self, user_id: UUID, version: int) -> None:
        raise ConnectionError("synthetic redis outage")


class Stack:
    def __init__(self, settings: Any, redis: Redis, *, redis_fails: bool = False) -> None:
        self.events = build_event_registry()
        store_type = FailingRedisVersionStore if redis_fails else RedisAccessStateStore
        self.access_state = store_type(redis, ttl_seconds=60)
        self.sessions = AuthSessionService(
            repository_for=SqlAlchemyAuthRepository,
            account_reader_for=UsersAccountReader,
            outbox_for=lambda session: OutboxStore(session, self.events),
            tokens=JwtAccessTokenSigner(
                secret=settings.jwt_secret_key,
                algorithm=settings.jwt_algorithm,
                access_expire_minutes=settings.access_token_expire_minutes,
            ),
            refresh_tokens=OpaqueRefreshTokenGenerator(),
            access_state=RedisAccessStateStore(redis, ttl_seconds=60),
            refresh_expire_days=30,
        )

    async def apply(
        self,
        session: AsyncSession,
        user_id: UUID,
        *,
        add: NewAccountHold | None = None,
        release: HoldRelease | None = None,
        cause: StatusChangeCause = StatusChangeCause.MODERATION_APPLIED,
    ) -> AccountStatusChange | None:
        return await apply_account_hold(
            SqlAlchemyAccountHoldRepository(session),
            OutboxStore(session, self.events),
            self.sessions,
            self.access_state,
            session,
            user_id=user_id,
            add=add,
            release=release,
            cause=cause,
            now=datetime.now(UTC),
        )


def _run[T](
    settings: Any,
    scenario: Callable[[Stack, Redis], Awaitable[T]],
    *,
    redis_fails: bool = False,
) -> T:
    async def runner() -> T:
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        try:
            return await scenario(Stack(settings, redis, redis_fails=redis_fails), redis)
        finally:
            await redis.aclose()

    return asyncio.run(runner())


async def _seed_user(session_maker: async_sessionmaker[AsyncSession]) -> UUID:
    user_id = uuid4()
    async with session_maker() as session:
        session.add(
            UserModel(
                **app_profile_fields(),
                id=user_id,
                role="user",
                authorization_version=1,
                created_at=datetime.now(UTC),
            )
        )
        await session.commit()
    return user_id


async def _open_sessions(
    stack: Stack, session_maker: async_sessionmaker[AsyncSession], user_id: UUID, count: int
) -> None:
    async with session_maker() as session:
        for _ in range(count):
            await stack.sessions.issue_session(session, user_id, INTEGRATION_DEVICE)
        await session.commit()


async def _state(session_maker: async_sessionmaker[AsyncSession], user_id: UUID) -> dict[str, Any]:
    async with session_maker() as session:
        user = (
            await session.execute(
                select(
                    UserModel.status,
                    UserModel.status_until,
                    UserModel.status_reason_code,
                    UserModel.authorization_version,
                ).where(UserModel.id == user_id)
            )
        ).one()
        active_sessions = (
            await session.execute(
                select(AuthSessionModel.id).where(
                    AuthSessionModel.user_id == user_id, AuthSessionModel.revoked_at.is_(None)
                )
            )
        ).all()
        holds = (
            await session.execute(
                select(UserAccountHoldModel.kind, UserAccountHoldModel.released_at)
                .where(UserAccountHoldModel.user_id == user_id)
                .order_by(UserAccountHoldModel.created_at)
            )
        ).all()
        status_events = (
            await session.execute(
                select(OutboxEventModel.payload)
                .where(
                    OutboxEventModel.name == "users.user.status_changed",
                    OutboxEventModel.aggregate_id == user_id,
                )
                .order_by(OutboxEventModel.aggregate_seq)
            )
        ).scalars()
        return {
            "status": user.status,
            "status_until": user.status_until,
            "status_reason_code": user.status_reason_code,
            "version": user.authorization_version,
            "active_sessions": len(active_sessions),
            "holds": [(row.kind, row.released_at is not None) for row in holds],
            "status_events": [payload["status"] for payload in status_events],
        }


async def _redis_version(redis: Redis, user_id: UUID) -> int | None:
    raw = await redis.get(user_version_key(user_id))
    return int(raw) if raw is not None else None


def _deletion() -> NewAccountHold:
    return NewAccountHold(
        kind=AccountHoldKind.DELETION,
        source=AccountHoldSource.USER,
        source_ref=uuid4(),
        starts_at=datetime.now(UTC),
    )


def _suspension(source_ref: UUID, ends_at: datetime) -> NewAccountHold:
    return NewAccountHold(
        kind=AccountHoldKind.SUSPENSION,
        source=AccountHoldSource.REPORTS_ACTION,
        source_ref=source_ref,
        starts_at=datetime.now(UTC),
        ends_at=ends_at,
        reason_code="P3",
    )


def test_a_deletion_hold_revokes_every_session_and_writes_the_version_after_the_commit(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(stack: Stack, redis: Redis) -> tuple[dict[str, Any], int | None, int | None]:
        user_id = await _seed_user(integration_session_maker)
        await _open_sessions(stack, integration_session_maker, user_id, 2)
        async with integration_session_maker() as session:
            await stack.apply(
                session, user_id, add=_deletion(), cause=StatusChangeCause.DELETION_REQUESTED
            )
            before_commit = await _redis_version(redis, user_id)
            await SqlAlchemyUnitOfWork(session).commit()
        return (
            await _state(integration_session_maker, user_id),
            before_commit,
            await _redis_version(redis, user_id),
        )

    state, before_commit, after_commit = _run(integration_settings, scenario)

    assert state["status"] == "deletion_requested"
    assert state["version"] == 2
    assert state["active_sessions"] == 0
    assert state["holds"] == [("deletion", False)]
    assert state["status_events"] == ["deletion_requested"]
    assert (before_commit, after_commit) == (None, 2)


def test_a_rolled_back_deletion_leaves_sessions_holds_outbox_and_redis_unchanged(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(stack: Stack, redis: Redis) -> tuple[dict[str, Any], int | None]:
        user_id = await _seed_user(integration_session_maker)
        await _open_sessions(stack, integration_session_maker, user_id, 2)
        async with integration_session_maker() as session:
            await stack.apply(
                session, user_id, add=_deletion(), cause=StatusChangeCause.DELETION_REQUESTED
            )
            unit_of_work = SqlAlchemyUnitOfWork(session)
            await unit_of_work.rollback()
            await unit_of_work.commit()
        return await _state(integration_session_maker, user_id), await _redis_version(
            redis, user_id
        )

    state, redis_version = _run(integration_settings, scenario)

    assert state["status"] == "active"
    assert state["version"] == 1
    assert state["active_sessions"] == 2
    assert state["holds"] == []
    assert state["status_events"] == []
    assert redis_version is None


def test_a_redis_outage_after_the_commit_keeps_the_change_and_logs_a_warning(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    ends_at = datetime.now(UTC) + timedelta(days=7)

    async def scenario(stack: Stack, redis: Redis) -> dict[str, Any]:
        user_id = await _seed_user(integration_session_maker)
        async with integration_session_maker() as session:
            await stack.apply(session, user_id, add=_suspension(uuid4(), ends_at))
            await SqlAlchemyUnitOfWork(session).commit()
        return await _state(integration_session_maker, user_id)

    with caplog.at_level(logging.WARNING, logger=OPERATION_LOGGER):
        state = _run(integration_settings, scenario, redis_fails=True)

    assert (state["status"], state["status_until"], state["status_reason_code"]) == (
        "suspended",
        ends_at,
        "P3",
    )
    assert [record.getMessage().split()[0] for record in caplog.records] == [
        "authorization_version_write_failed"
    ]


def test_releasing_a_hold_that_does_not_decide_changes_nothing(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    suspension_ref = uuid4()

    async def scenario(stack: Stack, redis: Redis) -> tuple[dict[str, Any], dict[str, Any]]:
        user_id = await _seed_user(integration_session_maker)
        async with integration_session_maker() as session:
            await stack.apply(
                session, user_id, add=_suspension(suspension_ref, datetime.now(UTC) + timedelta(1))
            )
            await stack.apply(
                session, user_id, add=_deletion(), cause=StatusChangeCause.DELETION_REQUESTED
            )
            await SqlAlchemyUnitOfWork(session).commit()
        before = await _state(integration_session_maker, user_id)
        async with integration_session_maker() as session:
            change = await stack.apply(
                session,
                user_id,
                release=HoldRelease(suspension_ref, HoldReleaseCause.MODERATION_ENDED),
                cause=StatusChangeCause.MODERATION_ENDED,
            )
            assert change is None
            await SqlAlchemyUnitOfWork(session).commit()
        return before, await _state(integration_session_maker, user_id)

    before, after = _run(integration_settings, scenario)

    assert before["status"] == "deletion_requested"
    assert after["holds"] == [("suspension", True), ("deletion", False)]
    for key in ("status", "status_until", "version", "status_events"):
        assert after[key] == before[key], key


def test_a_redelivered_hold_adds_nothing(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    source_ref = uuid4()
    ends_at = datetime.now(UTC) + timedelta(days=7)

    async def scenario(stack: Stack, redis: Redis) -> dict[str, Any]:
        user_id = await _seed_user(integration_session_maker)
        for _ in range(2):
            async with integration_session_maker() as session:
                await stack.apply(session, user_id, add=_suspension(source_ref, ends_at))
                await SqlAlchemyUnitOfWork(session).commit()
        return await _state(integration_session_maker, user_id)

    state = _run(integration_settings, scenario)

    assert state["holds"] == [("suspension", False)]
    assert state["version"] == 2
    assert state["status_events"] == ["suspended"]


def test_releasing_a_deletion_hold_by_its_source_ref_changes_nothing(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    deletion = _deletion()
    assert deletion.source_ref is not None
    source_ref = deletion.source_ref

    async def scenario(stack: Stack, redis: Redis) -> tuple[dict[str, Any], dict[str, Any]]:
        user_id = await _seed_user(integration_session_maker)
        async with integration_session_maker() as session:
            await stack.apply(
                session, user_id, add=deletion, cause=StatusChangeCause.DELETION_REQUESTED
            )
            await SqlAlchemyUnitOfWork(session).commit()
        before = await _state(integration_session_maker, user_id)
        async with integration_session_maker() as session:
            change = await stack.apply(
                session,
                user_id,
                release=HoldRelease(source_ref, HoldReleaseCause.MODERATION_REVERTED),
                cause=StatusChangeCause.MODERATION_REVERTED,
            )
            assert change is None
            await SqlAlchemyUnitOfWork(session).commit()
        return before, await _state(integration_session_maker, user_id)

    before, after = _run(integration_settings, scenario)

    assert after == before
    assert after["status"] == "deletion_requested"
    assert after["holds"] == [("deletion", False)]


def test_releasing_a_ban_over_a_suspension_stores_suspended_and_emits_once(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    ban_ref = uuid4()
    ends_at = datetime.now(UTC) + timedelta(days=7)
    ban = NewAccountHold(
        kind=AccountHoldKind.BAN,
        source=AccountHoldSource.REPORTS_ACTION,
        source_ref=ban_ref,
        starts_at=datetime.now(UTC),
        reason_code="P9",
    )

    async def scenario(stack: Stack, redis: Redis) -> tuple[dict[str, Any], dict[str, Any]]:
        user_id = await _seed_user(integration_session_maker)
        async with integration_session_maker() as session:
            await stack.apply(session, user_id, add=_suspension(uuid4(), ends_at))
            await stack.apply(session, user_id, add=ban)
            await SqlAlchemyUnitOfWork(session).commit()
        before = await _state(integration_session_maker, user_id)
        async with integration_session_maker() as session:
            await stack.apply(
                session,
                user_id,
                release=HoldRelease(ban_ref, HoldReleaseCause.MODERATION_REVERTED),
                cause=StatusChangeCause.MODERATION_REVERTED,
            )
            await SqlAlchemyUnitOfWork(session).commit()
        return before, await _state(integration_session_maker, user_id)

    before, after = _run(integration_settings, scenario)

    assert before["status"] == "banned"
    assert (after["status"], after["status_until"], after["status_reason_code"]) == (
        "suspended",
        ends_at,
        "P3",
    )
    assert after["version"] == before["version"] + 1
    assert after["holds"] == [("suspension", False), ("ban", True)]
    assert after["status_events"][len(before["status_events"]) :] == ["suspended"]
