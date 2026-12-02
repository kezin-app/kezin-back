import asyncio
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.accounts import AccountSummary
from app.common.contracts.people import PersonRefValue
from app.common.events.envelope import DomainEvent
from app.modules.blocks.application.use_cases.create_block import CreateBlockUseCase
from app.modules.blocks.domain.entities import Block
from app.modules.blocks.domain.exceptions import (
    BlockTargetNotAllowedError,
    BlockTargetNotFoundError,
    CannotBlockSelfError,
)

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
ME, TARGET = uuid4(), uuid4()


def _summary(*, role: str = "user", status: str = "active") -> AccountSummary:
    return AccountSummary(TARGET, role, status, None, None, None, None, 1)  # type: ignore[arg-type]


class _Blocks:
    def __init__(self, existing: Block | None = None) -> None:
        self.existing = existing
        self.inserted: list[tuple[UUID, UUID, datetime]] = []

    async def insert_if_absent(
        self, blocker_id: UUID, blocked_id: UUID, *, created_at: datetime
    ) -> Block | None:
        if self.existing is not None:
            return None
        self.inserted.append((blocker_id, blocked_id, created_at))
        self.existing = Block(uuid4(), blocker_id, blocked_id, created_at)
        return self.existing

    async def get(self, blocker_id: UUID, blocked_id: UUID) -> Block | None:
        return self.existing


class _Accounts:
    def __init__(self, summary: AccountSummary | None) -> None:
        self.summary = summary

    async def get_account_summary(self, user_id: UUID) -> AccountSummary | None:
        return self.summary


class _People:
    def __init__(self, present: bool = True) -> None:
        self.present = present

    async def get_person_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, PersonRefValue]:
        if not self.present:
            return {}
        return {TARGET: PersonRefValue(TARGET, "Aigerim", None, False, False)}


class _Outbox:
    def __init__(self) -> None:
        self.events: list[DomainEvent] = []

    async def emit(self, event: DomainEvent) -> Any:
        self.events.append(event)


class _UnitOfWork:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None: ...


def _run(
    *,
    summary: AccountSummary | None = None,
    existing: Block | None = None,
    people_present: bool = True,
    blocked_id: UUID = TARGET,
):
    blocks, outbox, uow = _Blocks(existing), _Outbox(), _UnitOfWork()
    use_case = CreateBlockUseCase(
        blocks,  # type: ignore[arg-type]
        _Accounts(summary or _summary()),  # type: ignore[arg-type]
        _People(people_present),  # type: ignore[arg-type]
        outbox,  # type: ignore[arg-type]
        uow,
        clock=lambda: NOW,
    )
    try:
        result = asyncio.run(use_case.execute(ME, blocked_id))
    except Exception:
        return blocks, outbox, uow, None
    return blocks, outbox, uow, result


def test_a_new_block_is_created_with_one_event_and_one_commit() -> None:
    blocks, outbox, uow, result = _run()

    assert result is not None and result.created
    assert blocks.inserted == [(ME, TARGET, NOW)]
    assert [event.name for event in outbox.events] == ["blocks.block.created"]
    payload = outbox.events[0].payload
    assert (payload["blocker_id"], payload["blocked_id"], payload["created_at"]) == (
        ME,
        TARGET,
        NOW,
    )
    assert uow.commits == 1
    assert result.entry.blocked_user.display_name == "Aigerim"


def test_an_existing_block_is_returned_without_a_second_event() -> None:
    existing = Block(uuid4(), ME, TARGET, datetime(2026, 11, 1, tzinfo=UTC))

    _, outbox, uow, result = _run(existing=existing)

    assert result is not None and not result.created
    assert result.entry.block == existing
    assert outbox.events == []
    assert uow.commits == 1


def test_a_banned_or_suspended_user_can_be_blocked() -> None:
    for status in ("banned", "suspended"):
        _, _, _, result = _run(summary=_summary(status=status))
        assert result is not None and result.created


@pytest.mark.parametrize("status", ["deleted", "deletion_requested"])
def test_a_deleted_or_deletion_pending_target_is_not_found(status: str) -> None:
    with pytest.raises(BlockTargetNotFoundError):
        _raise(_summary(status=status))


def test_an_unknown_target_is_not_found() -> None:
    use_case = CreateBlockUseCase(
        _Blocks(),  # type: ignore[arg-type]
        _Accounts(None),  # type: ignore[arg-type]
        _People(),  # type: ignore[arg-type]
        _Outbox(),  # type: ignore[arg-type]
        _UnitOfWork(),
        clock=lambda: NOW,
    )

    with pytest.raises(BlockTargetNotFoundError):
        asyncio.run(use_case.execute(ME, TARGET))


@pytest.mark.parametrize("role", ["support", "moderator", "admin", "super_admin"])
def test_a_staff_target_is_not_allowed(role: str) -> None:
    with pytest.raises(BlockTargetNotAllowedError):
        _raise(_summary(role=role))


def test_a_self_block_is_refused_before_any_lookup() -> None:
    use_case = CreateBlockUseCase(
        _Blocks(),  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        _Outbox(),  # type: ignore[arg-type]
        _UnitOfWork(),
    )

    with pytest.raises(CannotBlockSelfError):
        asyncio.run(use_case.execute(ME, ME))


def test_a_missing_person_reference_commits_nothing() -> None:
    _, _, uow, result = _run(people_present=False)

    assert result is None
    assert uow.commits == 0


def _raise(summary: AccountSummary) -> None:
    use_case = CreateBlockUseCase(
        _Blocks(),  # type: ignore[arg-type]
        _Accounts(summary),  # type: ignore[arg-type]
        _People(),  # type: ignore[arg-type]
        _Outbox(),  # type: ignore[arg-type]
        _UnitOfWork(),
        clock=lambda: NOW,
    )
    asyncio.run(use_case.execute(ME, TARGET))
