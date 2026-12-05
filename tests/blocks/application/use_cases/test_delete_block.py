import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.events.envelope import DomainEvent
from app.modules.blocks.application.use_cases.delete_block import DeleteBlockUseCase
from app.modules.blocks.domain.entities import Block
from app.modules.blocks.domain.exceptions import BlockNotFoundError

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
ME, TARGET = uuid4(), uuid4()


class _Blocks:
    def __init__(self, existing: Block | None) -> None:
        self.existing = existing
        self.deleted: list[tuple[UUID, UUID]] = []

    async def delete(self, blocker_id: UUID, blocked_id: UUID) -> Block | None:
        self.deleted.append((blocker_id, blocked_id))
        return self.existing


class _Outbox:
    def __init__(self) -> None:
        self.events: list[DomainEvent] = []

    async def emit(self, event: DomainEvent) -> Any:
        self.events.append(event)


class _UnitOfWork:
    commits = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None: ...


def _use_case(existing: Block | None) -> tuple[DeleteBlockUseCase, _Blocks, _Outbox, _UnitOfWork]:
    blocks, outbox, uow = _Blocks(existing), _Outbox(), _UnitOfWork()
    return (
        DeleteBlockUseCase(blocks, outbox, uow, clock=lambda: NOW),  # type: ignore[arg-type]
        blocks,
        outbox,
        uow,
    )


def test_unblocking_deletes_the_row_and_emits_one_unblocked_event() -> None:
    block = Block(uuid4(), ME, TARGET, datetime(2026, 11, 1, tzinfo=UTC))
    use_case, blocks, outbox, uow = _use_case(block)

    asyncio.run(use_case.execute(ME, TARGET))

    assert blocks.deleted == [(ME, TARGET)]
    assert [event.name for event in outbox.events] == ["blocks.block.removed"]
    event = outbox.events[0]
    assert event.aggregate_id == block.id
    assert dict(event.payload) == {
        "blocker_id": ME,
        "blocked_id": TARGET,
        "removed_at": NOW,
        "reason": "unblocked",
    }
    assert uow.commits == 1


def test_an_unknown_pair_is_block_not_found_and_commits_nothing() -> None:
    use_case, _, outbox, uow = _use_case(None)

    with pytest.raises(BlockNotFoundError):
        asyncio.run(use_case.execute(ME, TARGET))

    assert outbox.events == [] and uow.commits == 0
