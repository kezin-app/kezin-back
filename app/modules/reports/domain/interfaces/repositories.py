from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.reports.domain.entities import CaseRecord, NewCase, NewCaseSnapshot
from app.modules.reports.domain.enums import Category, TargetType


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
