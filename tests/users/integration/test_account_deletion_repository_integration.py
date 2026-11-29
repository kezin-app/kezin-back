"""`AccountDeletionRepository` erasure reads on PostgreSQL, and `ProcessAccountDeletionsUseCase`
on real sessions when one request fails in the middle of its transaction (users story 3-8)."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.idempotency.models import IdempotencyKeyModel
from app.common.idempotency.store import delete_for_principal
from app.core.database import SqlAlchemyUnitOfWork
from app.core.dependencies import build_event_registry
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.users.application.use_cases.process_account_deletions import (
    ProcessAccountDeletionsUseCase,
)
from app.modules.users.domain.enums import DeletionStatus
from app.modules.users.infrastructure.integrations.empty_open_matters_reader import (
    EmptyOpenMattersReader,
)
from app.modules.users.infrastructure.integrations.weekday_working_day_calendar_reader import (
    WeekdayWorkingDayCalendarReader,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_account_deletion_repository import (
    SqlAlchemyAccountDeletionRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_account_hold_repository import (
    SqlAlchemyAccountHoldRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_data_export_repository import (
    SqlAlchemyDataExportRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAccountHoldModel,
    UserDeletionModel,
    UserModel,
)
from tests.access_state import AccessStateStoreSpy
from tests.integration_helpers import app_profile_fields
from tests.users.fakes import DataExportStorageFake, SessionServiceSpy

pytestmark = pytest.mark.integration

FAR = date(2027, 3, 1)


async def _seed_request(
    session_maker: async_sessionmaker[AsyncSession],
    *,
    due_on: date = FAR,
    status: str = "sign_in_blocked",
) -> tuple[UUID, UUID]:
    """A user in `deletion_requested` with its hold and its request; returns (user, request)."""
    user_id, deletion_id = uuid4(), uuid4()
    now = datetime.now(UTC)
    async with session_maker() as session:
        session.add(
            UserModel(
                **app_profile_fields(),
                id=user_id,
                role="user",
                status="deletion_requested",
                authorization_version=2,
                created_at=now,
            )
        )
        await session.flush()
        session.add(
            UserDeletionModel(
                id=deletion_id,
                user_id=user_id,
                source="user",
                reason="user_request",
                requested_at=now,
                verified_at=now,
                sign_in_blocked_at=now,
                due_on=due_on,
                status=status,
                completed_at=now if status == "completed" else None,
            )
        )
        session.add(
            UserAccountHoldModel(
                hold_id=uuid4(),
                user_id=user_id,
                kind="deletion",
                source="user",
                source_ref=deletion_id,
                starts_at=now,
                created_at=now,
            )
        )
        await session.commit()
    return user_id, deletion_id


def test_lock_sign_in_blocked_returns_only_a_request_that_is_still_sign_in_blocked(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    async def scenario() -> None:
        user_id, pending = await _seed_request(integration_session_maker)
        _, completed = await _seed_request(integration_session_maker, status="completed")
        async with integration_session_maker() as session:
            repository = SqlAlchemyAccountDeletionRepository(session)
            locked = await repository.lock_sign_in_blocked(pending)
            assert locked is not None
            assert (locked.id, locked.user_id, locked.status, locked.due_on) == (
                pending,
                user_id,
                DeletionStatus.SIGN_IN_BLOCKED,
                FAR,
            )
            assert await repository.lock_sign_in_blocked(completed) is None
            assert await repository.lock_sign_in_blocked(uuid4()) is None

    asyncio.run(scenario())


def test_list_sign_in_blocked_pages_by_due_date_then_id(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    async def scenario() -> None:
        _, late = await _seed_request(integration_session_maker, due_on=date(2027, 3, 9))
        _, early = await _seed_request(integration_session_maker, due_on=date(2027, 3, 1))
        _, same_a = await _seed_request(integration_session_maker, due_on=date(2027, 3, 4))
        _, same_b = await _seed_request(integration_session_maker, due_on=date(2027, 3, 4))
        await _seed_request(integration_session_maker, due_on=date(2027, 2, 1), status="completed")
        expected = [early, *sorted([same_a, same_b]), late]
        async with integration_session_maker() as session:
            repository = SqlAlchemyAccountDeletionRepository(session)
            first = await repository.list_sign_in_blocked(limit=2)
            second = await repository.list_sign_in_blocked(limit=2, after=first[-1])
            third = await repository.list_sign_in_blocked(limit=2, after=second[-1])

        # The first page ends inside the pair that shares a due date.
        assert [item.id for item in first] == expected[:2]
        assert [item.id for item in second] == expected[2:]
        assert third == []

    asyncio.run(scenario())


def test_a_request_that_fails_in_its_transaction_is_rolled_back_while_another_commits(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    events = build_event_registry()
    access_state = AccessStateStoreSpy()

    async def scenario() -> None:
        failing_user, failing = await _seed_request(
            integration_session_maker, due_on=date(2027, 3, 1)
        )
        healthy_user, healthy = await _seed_request(
            integration_session_maker, due_on=date(2027, 3, 2)
        )
        async with integration_session_maker() as session:
            now = datetime.now(UTC)
            for principal in (failing_user, healthy_user):
                session.add(
                    IdempotencyKeyModel(
                        scope="tests_create_note",
                        principal_id=principal,
                        key=uuid4(),
                        request_hash=uuid4().hex,
                        state="completed",
                        response_status=201,
                        response_body={"title": "Synthetic"},
                        created_at=now,
                        expires_at=now + timedelta(days=7),
                    )
                )
            await session.commit()

        async def delete_then_fail(session: AsyncSession, user_id: UUID) -> int:
            # By now `deleted_at`, the status and its event are written in this transaction.
            deleted = await delete_for_principal(session, user_id)
            if user_id == failing_user:
                raise RuntimeError("synthetic failure")
            return deleted

        async with integration_session_maker() as listing:
            outcome = await ProcessAccountDeletionsUseCase(
                SqlAlchemyAccountDeletionRepository(listing),
                SqlAlchemyUnitOfWork(listing),
                integration_session_maker,
                holds_for=SqlAlchemyAccountHoldRepository,
                deletions_for=SqlAlchemyAccountDeletionRepository,
                exports_for=SqlAlchemyDataExportRepository,
                storage=DataExportStorageFake(),
                outbox_for=lambda session: OutboxStore(session, events),
                unit_of_work_for=SqlAlchemyUnitOfWork,
                delete_idempotency_keys=delete_then_fail,
                open_matters=EmptyOpenMattersReader(),
                working_days=WeekdayWorkingDayCalendarReader(),
                sessions=cast(Any, SessionServiceSpy()),
                access_state=access_state,
            ).execute()

        assert (outcome.erased, outcome.failed, outcome.skipped) == (1, 1, 0)

        async with integration_session_maker() as session:

            async def state(user_id: UUID, deletion_id: UUID) -> tuple[Any, ...]:
                user = (
                    await session.execute(select(UserModel).where(UserModel.id == user_id))
                ).scalar_one()
                deletion = await session.get(UserDeletionModel, deletion_id)
                assert deletion is not None
                names = (
                    await session.scalars(
                        select(OutboxEventModel.name)
                        .where(OutboxEventModel.aggregate_id == user_id)
                        .order_by(OutboxEventModel.aggregate_seq)
                    )
                ).all()
                keys = (
                    await session.scalars(
                        select(IdempotencyKeyModel.key).where(
                            IdempotencyKeyModel.principal_id == user_id
                        )
                    )
                ).all()
                return (
                    user.status,
                    user.deleted_at is not None,
                    user.display_name,
                    user.authorization_version,
                    deletion.status,
                    list(names),
                    len(keys),
                )

            assert await state(failing_user, failing) == (
                "deletion_requested",
                False,
                "Seed User",
                2,
                "sign_in_blocked",
                [],
                1,
            )
            assert await state(healthy_user, healthy) == (
                "deleted",
                True,
                None,
                3,
                "completed",
                ["users.user.status_changed", "users.user.deleted"],
                0,
            )
        # Only the committed erasure wrote its version to the access-state store.
        assert access_state.versions == [(healthy_user, 3)]

    asyncio.run(scenario())
