"""Blocks follow the account (story 12-5; blocks.md §6.2; BRQ-11 4.7; Decision Q-AUTH-1).

Repository methods against PostgreSQL, then the producer-consumer test: a block, a real deletion
request through the API, the real worker and the real users job, the `users.user.deleted` v2
payload the users module wrote, and `blocks.remove_user_blocks`. The merge test emits the event
through the real users builder."""

import asyncio
from collections.abc import Generator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import dependencies
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.outbox.models import OutboxEventModel
from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel
from app.modules.blocks.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyBlockRepository,
)
from app.modules.users.domain.events import user_merged_event
from tests.integration_helpers import create_authenticated_user, run_db_operation
from tests.outbox_harness import OutboxHarness
from tests.sms_sign_in import discard_sms, restore_sms
from tests.users.fakes import DataExportStorageFake
from tests.users.integration.test_process_account_deletions_integration import (
    _deleting_user,
    _run_job,
    _set_due_on,
)

pytestmark = pytest.mark.integration

BASE = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


@pytest.fixture(autouse=True)
def storage(monkeypatch: pytest.MonkeyPatch) -> DataExportStorageFake:
    fake = DataExportStorageFake()
    monkeypatch.setattr(dependencies, "get_worker_object_storage", lambda: fake)
    return fake


def _seed(*pairs: tuple[UUID, UUID]) -> None:
    async def operation(session: Any) -> None:
        for offset, (blocker, blocked) in enumerate(pairs):
            session.add(
                BlockModel(
                    blocker_id=blocker, blocked_id=blocked, created_at=BASE + timedelta(days=offset)
                )
            )
        await session.commit()

    run_db_operation(operation)


def _pairs(*people: UUID) -> set[tuple[UUID, UUID]]:
    """The pairs that involve any of `people` (the table is not reset between these tests)."""

    async def operation(session: Any) -> set[tuple[UUID, UUID]]:
        rows = await session.execute(select(BlockModel.blocker_id, BlockModel.blocked_id))
        return {
            (row.blocker_id, row.blocked_id)
            for row in rows
            if row.blocker_id in people or row.blocked_id in people
        }

    return run_db_operation(operation)


def _removed_events() -> list[OutboxEventModel]:
    async def operation(session: Any) -> list[OutboxEventModel]:
        rows = await session.execute(
            select(OutboxEventModel)
            .where(OutboxEventModel.name == "blocks.block.removed")
            .order_by(OutboxEventModel.occurred_at)
        )
        return list(rows.scalars())

    return run_db_operation(operation)


def test_delete_all_of_user_removes_both_directions_and_returns_the_rows() -> None:
    user, a, b, c = uuid4(), uuid4(), uuid4(), uuid4()
    _seed((user, a), (b, user), (a, b), (c, a))

    async def operation(session: Any) -> list[Any]:
        removed = await SqlAlchemyBlockRepository(session).delete_all_of_user(user)
        await session.commit()
        return removed

    removed = run_db_operation(operation)

    assert [(row.blocker_id, row.blocked_id) for row in removed] == [(user, a), (b, user)]
    assert _pairs(user, a, b, c) == {(a, b), (c, a)}


def test_move_user_blocks_re_attributes_both_directions_and_drops_duplicates_and_self_blocks() -> (
    None
):
    provisional, merged, x, y, z = (uuid4() for _ in range(5))
    _seed(
        (provisional, x),  # moves: merged blocks x
        (provisional, y),  # duplicate of (merged, y): dropped
        (merged, y),
        (z, provisional),  # moves: z blocks merged
        (provisional, merged),  # would become a self-block: dropped
        (merged, provisional),  # would become a self-block: dropped
        (x, provisional),  # duplicate of nothing: moves
    )

    async def operation(session: Any) -> int:
        moved = await SqlAlchemyBlockRepository(session).move_user_blocks(provisional, merged)
        await session.commit()
        return moved

    moved = run_db_operation(operation)

    assert moved == 3
    assert _pairs(provisional, merged, x, y, z) == {
        (merged, x),
        (merged, y),
        (z, merged),
        (x, merged),
    }


def test_moved_blocks_keep_their_creation_time() -> None:
    provisional, merged, x = uuid4(), uuid4(), uuid4()
    _seed((provisional, x))

    async def operation(session: Any) -> None:
        await SqlAlchemyBlockRepository(session).move_user_blocks(provisional, merged)
        await session.commit()

    run_db_operation(operation)

    async def created_at(session: Any) -> datetime:
        return (
            await session.execute(
                select(BlockModel.created_at).where(BlockModel.blocker_id == merged)
            )
        ).scalar_one()

    assert run_db_operation(created_at) == BASE


def test_deleting_an_account_through_the_users_flow_removes_its_blocks_and_emits_removed(
    client: TestClient, integration_settings: Any
) -> None:
    leaving = _deleting_user(client, integration_settings)
    friend = create_authenticated_user(client, integration_settings)
    stranger = create_authenticated_user(client, integration_settings)
    _seed((leaving.id, stranger.id), (friend.id, leaving.id), (friend.id, stranger.id))
    _set_due_on(leaving.id, date.today() - timedelta(days=1))

    _run_job(integration_settings)

    assert _pairs(leaving.id, friend.id, stranger.id) == {(friend.id, stranger.id)}
    removed = _removed_events()
    assert len(removed) == 2
    assert {event.payload["reason"] for event in removed} == {"account_deleted"}
    assert {(event.payload["blocker_id"], event.payload["blocked_id"]) for event in removed} == {
        (str(leaving.id), str(stranger.id)),
        (str(friend.id), str(leaving.id)),
    }


def test_a_merge_event_moves_the_blocks_through_the_real_worker_and_emits_nothing(
    client: TestClient, integration_settings: Any
) -> None:
    provisional, merged, x = (
        create_authenticated_user(client, integration_settings) for _ in range(3)
    )
    _seed((provisional.id, x.id), (x.id, provisional.id), (provisional.id, merged.id))
    event = user_merged_event(
        user_id=provisional.id, merged_into_user_id=merged.id, merged_at=datetime.now(UTC)
    )

    async def scenario() -> None:
        async with OutboxHarness(
            integration_settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            await harness.emit(
                event.aggregate_id,
                name=event.name,
                payload=event.payload,
                version=event.version,
            )
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())

    assert _pairs(provisional.id, merged.id, x.id) == {(merged.id, x.id), (x.id, merged.id)}
    assert _removed_events() == []
