from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.reports.domain.entities import (
    CaseRecord,
    CaseToClose,
    CaseViewRecord,
    DecisionRecord,
    ModerationActionRecord,
    NewCase,
    NewCaseSnapshot,
    NewModerationAction,
)
from app.modules.reports.domain.enums import Category, CloseReason, TargetType


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...


class CaseNumberRepository(Protocol):
    async def allocate(self, created_at: datetime) -> str:
        """Next `KZ-<year>-<6 digits>` in the caller's transaction (one statement, row-locked)."""
        ...


class OpenCaseConflictError(Exception):
    """The insert lost the race against an open case of the same reporter and target (A3)."""


class ReportCaseRepository(Protocol):
    async def find_open_report(
        self,
        reporter_user_id: UUID,
        target_type: TargetType,
        target_id: UUID | None,
        category: Category,
    ) -> CaseRecord | None:
        """The reporter's not closed `report` case on the target (BRQ-11 A3; every category for
        a message, BRQ-09 A9)."""
        ...

    async def add_case(
        self,
        case: NewCase,
        snapshot: NewCaseSnapshot | None,
        evidence_media_ids: Sequence[UUID],
    ) -> CaseRecord:
        """Insert the snapshot, the case, its `received` history row and the evidence links in
        one savepoint. Raises `OpenCaseConflictError` when the duplicate indexes reject it; the
        savepoint is rolled back and the caller's transaction stays usable."""
        ...

    async def group_on_target(
        self, case_id: UUID, target_type: TargetType, target_id: UUID, owner_user_id: UUID | None
    ) -> None:
        """Group the case with the other open cases on the same target (BRQ-13 A3): join the open
        `target` group, or open one when another open case exists."""
        ...


class CaseViewRepository(Protocol):
    async def get_own_case(self, user_id: UUID, case_id: UUID) -> CaseViewRecord | None:
        """The caller's own `report` or `appeal` case; None for any other id (BRQ-11 S2)."""
        ...


class CaseClosingRepository(Protocol):
    async def list_answered_due(self, now: datetime, limit: int) -> Sequence[UUID]:
        """Ids of `answered` cases whose appeal window ended, oldest window first."""
        ...

    async def lock_case(self, case_id: UUID) -> CaseToClose | None:
        """Lock the case row and read what closing needs; None when it is gone."""
        ...

    async def close(
        self, case_id: UUID, reason: CloseReason, retention_until: datetime, closed_at: datetime
    ) -> None:
        """Write the closed state and the `closed` history row, and close the case group once
        every member is closed."""
        ...


class ModerationActionRepository(Protocol):
    async def case_exists(self, case_id: UUID) -> bool:
        """Lock the case row; False when it does not exist."""
        ...

    async def lock_action(self, action_id: UUID) -> ModerationActionRecord | None:
        """Lock the action row and read it with its derived `is_reverted`."""
        ...

    async def add(self, action: NewModerationAction) -> None: ...

    async def list_due_starts(self, now: datetime, limit: int) -> Sequence[UUID]:
        """Actions whose `starts_at` passed and whose `applied` was never emitted."""
        ...

    async def list_due_ends(self, now: datetime, limit: int) -> Sequence[UUID]:
        """Applied actions whose `ends_at` passed and whose `ended` was never emitted."""
        ...

    async def list_due_age_checks(self, now: datetime, limit: int) -> Sequence[UUID]:
        """Suspected-minor actions whose age check is due and undecided."""
        ...

    async def mark_applied_emitted(self, action_id: UUID, at: datetime) -> None: ...

    async def mark_ended_emitted(self, action_id: UUID, at: datetime) -> None: ...

    async def expire_age_check(self, action_id: UUID, at: datetime) -> None:
        """Set `age_check_outcome = expired` and `age_check_decided_at`."""
        ...


class DecisionRepository(Protocol):
    async def get_decision(self, subject_user_id: UUID, action_id: UUID) -> DecisionRecord | None:
        """The action when it is addressed to `subject_user_id`, is a decision (not approve,
        restore or lift) and was not rejected by its owner; else None."""
        ...
