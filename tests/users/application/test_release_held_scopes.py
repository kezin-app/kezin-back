import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any, cast
from uuid import UUID, uuid4

from app.common.contracts.open_matters import OpenMatter
from app.modules.users.application.use_cases.release_held_scopes import (
    ReleaseHeldScopesUseCase,
)
from app.modules.users.domain.entities import AccountDeletion, HeldScope, LegalHold
from app.modules.users.domain.enums import DeletionReason, DeletionSource, DeletionStatus
from tests.users.fakes import OutboxSpy, SessionWithInfo, UnitOfWorkSpy

NOW = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)


class _Deletions:
    def __init__(self) -> None:
        self.rows: dict[UUID, AccountDeletion] = {}
        self.holds: dict[UUID, list[LegalHold]] = {}
        self.finished: list[
            tuple[UUID, DeletionStatus, tuple[HeldScope, ...], datetime | None]
        ] = []
        self.failing: set[UUID] = set()

    def add(
        self,
        user_id: UUID,
        *scopes: HeldScope,
        status: DeletionStatus = DeletionStatus.PARTIALLY_HELD,
    ) -> UUID:
        row = AccountDeletion(
            id=uuid4(),
            user_id=user_id,
            source=DeletionSource.USER,
            reason=DeletionReason.USER_REQUEST,
            requested_at=NOW,
            verified_at=NOW,
            sign_in_blocked_at=NOW,
            due_on=date(2026, 12, 20),
            status=status,
            held_scopes=scopes,
        )
        self.rows[row.id] = row
        return row.id

    async def list_partially_held(
        self, *, limit: int, after: AccountDeletion | None = None
    ) -> Sequence[AccountDeletion]:
        rows = sorted(
            (r for r in self.rows.values() if r.status is DeletionStatus.PARTIALLY_HELD),
            key=lambda r: r.id,
        )
        if after is not None:
            rows = [r for r in rows if r.id > after.id]
        return rows[:limit]

    async def lock_partially_held(self, deletion_id: UUID) -> AccountDeletion | None:
        row = self.rows.get(deletion_id)
        if row is not None and row.user_id in self.failing:
            raise ConnectionError("synthetic failure")
        return row if row is not None and row.status is DeletionStatus.PARTIALLY_HELD else None

    async def list_active_legal_holds(self, user_id: UUID) -> Sequence[LegalHold]:
        return self.holds.get(user_id, [])

    async def finish_deletion(
        self,
        deletion_id: UUID,
        *,
        status: DeletionStatus,
        held_scopes: Sequence[HeldScope],
        completed_at: datetime | None,
    ) -> None:
        self.finished.append((deletion_id, status, tuple(held_scopes), completed_at))
        self.rows[deletion_id] = replace(
            self.rows[deletion_id], status=status, held_scopes=tuple(held_scopes)
        )


class _Matters:
    def __init__(self) -> None:
        self.cases: dict[UUID, tuple[OpenMatter, ...]] = {}

    async def get_open_matters(self, user_id: UUID) -> tuple[OpenMatter, ...]:
        return self.cases.get(user_id, ())


class _Rig:
    def __init__(self, batch_size: int = 100) -> None:
        self.deletions = _Deletions()
        self.matters = _Matters()
        self.outbox = OutboxSpy()
        self.units: list[UnitOfWorkSpy] = []

        @asynccontextmanager
        async def new_session() -> AsyncIterator[Any]:
            yield SessionWithInfo()

        def unit_of_work_for(_session: Any) -> UnitOfWorkSpy:
            unit = UnitOfWorkSpy()
            self.units.append(unit)
            return unit

        self.use_case = ReleaseHeldScopesUseCase(
            cast(Any, self.deletions),
            UnitOfWorkSpy(),
            new_session,
            deletions_for=lambda _session: cast(Any, self.deletions),
            outbox_for=lambda _session: cast(Any, self.outbox),
            unit_of_work_for=unit_of_work_for,
            open_matters=cast(Any, self.matters),
            clock=lambda: NOW,
            batch_size=batch_size,
        )

    def run(self) -> int:
        return asyncio.run(self.use_case.execute())


def _legal_hold(scope: HeldScope) -> LegalHold:
    return LegalHold(scope.hold_id, scope.module, scope.object_type, scope.object_ids)


def test_a_released_scope_is_emitted_once_and_the_request_completes() -> None:
    rig = _Rig()
    user_id = uuid4()
    scope = HeldScope(uuid4(), "chats", "message", (uuid4(),))
    deletion_id = rig.deletions.add(user_id, scope)

    assert rig.run() == 1
    assert rig.run() == 0

    [event] = rig.outbox.events
    assert event.name == "users.legal_hold.released"
    assert event.payload == {
        "hold_id": scope.hold_id,
        "user_id": user_id,
        "module": "chats",
        "object_type": "message",
        "object_ids": list(scope.object_ids),
        "released_at": NOW,
    }
    assert rig.deletions.finished == [(deletion_id, DeletionStatus.COMPLETED, (), NOW)]


def test_a_scope_that_is_still_held_stays_and_only_the_ended_one_is_emitted() -> None:
    rig = _Rig()
    user_id = uuid4()
    held = HeldScope(uuid4(), "media", "media", ())
    ended = HeldScope(uuid4(), "invitations", "invitation", (uuid4(),))
    deletion_id = rig.deletions.add(user_id, held, ended)
    rig.deletions.holds[user_id] = [_legal_hold(held)]

    assert rig.run() == 1

    assert [e.payload["module"] for e in rig.outbox.events] == ["invitations"]
    assert rig.deletions.finished == [(deletion_id, DeletionStatus.PARTIALLY_HELD, (held,), None)]


def test_an_open_matter_keeps_its_scope_until_the_case_closes() -> None:
    rig = _Rig()
    user_id, case_id = uuid4(), uuid4()
    scope = HeldScope(case_id, "chats", "message", ())
    rig.deletions.add(user_id, scope)
    rig.matters.cases[user_id] = (OpenMatter(case_id, "chats", "message", ()),)

    assert rig.run() == 0

    rig.matters.cases[user_id] = ()
    assert rig.run() == 1


def test_a_request_that_is_not_partially_held_is_left_alone() -> None:
    rig = _Rig()
    rig.deletions.add(
        uuid4(), HeldScope(uuid4(), "chats", "message", ()), status=DeletionStatus.COMPLETED
    )

    assert rig.run() == 0
    assert rig.outbox.events == []


def test_a_failing_request_is_rolled_back_and_the_others_are_still_released() -> None:
    rig = _Rig()
    broken, fine = uuid4(), uuid4()
    rig.deletions.add(broken, HeldScope(uuid4(), "chats", "message", ()))
    rig.deletions.add(fine, HeldScope(uuid4(), "media", "media", ()))
    rig.deletions.failing.add(broken)

    assert rig.run() == 1

    assert [e.payload["user_id"] for e in rig.outbox.events] == [fine]
    assert any(unit.rollbacks for unit in rig.units)


def test_batches_cover_every_partially_held_request() -> None:
    rig = _Rig(batch_size=2)
    for _ in range(5):
        rig.deletions.add(uuid4(), HeldScope(uuid4(), "chats", "message", ()))

    assert rig.run() == 5
