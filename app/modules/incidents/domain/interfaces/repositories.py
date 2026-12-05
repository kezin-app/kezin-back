from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.common.pagination.schemas import SortingMethod
from app.modules.incidents.domain.entities import (
    DeadlineCandidate,
    Incident,
    IncidentListFilter,
    IncidentStep,
    IncidentSummary,
    IncidentUserNotice,
    NewIncident,
    NewIncidentUserNotice,
)
from app.modules.incidents.domain.enums import IncidentClassification, IncidentStatus


class IncidentRepository(Protocol):
    async def take_next_sequence(self, year: int) -> int:
        """Increment the counter row of `year` (inserted at 1 on first use) and return the new
        value. The row stays locked until the caller's transaction ends, so concurrent
        registrations of one year wait and the numbers have no gaps."""
        ...

    async def insert_incident(self, incident: NewIncident) -> None: ...

    async def get_incident(self, incident_id: UUID) -> Incident | None: ...

    async def get_incident_for_update(self, incident_id: UUID) -> Incident | None:
        """Read the incident and lock its row until the caller's transaction ends, so concurrent
        writes to one incident run one after the other."""
        ...

    async def insert_step(self, step: IncidentStep) -> None:
        """Append one step (the table is append-only)."""
        ...

    async def update_lifecycle(
        self,
        incident_id: UUID,
        *,
        status: IncidentStatus,
        classification: IncidentClassification | None,
        authority_notified_at: datetime | None,
        users_notified_at: datetime | None = None,
    ) -> None:
        """Write the status, and the classification, `authority_notified_at` and
        `users_notified_at` when given (None leaves the column as it is). The database refuses a
        backward status and a second value of a set-once column."""
        ...

    async def insert_user_notice(self, notice: NewIncidentUserNotice) -> None:
        """Append one user notice (the table is append-only)."""
        ...

    async def list_steps(self, incident_id: UUID) -> Sequence[IncidentStep]:
        """Steps in recording order (`recorded_at`, then id)."""
        ...

    async def list_user_notices(self, incident_id: UUID) -> Sequence[IncidentUserNotice]:
        """Notices in sending order (`sent_at`, then id)."""
        ...

    async def list_page(
        self,
        incident_filter: IncidentListFilter,
        *,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> tuple[Sequence[IncidentSummary], int]:
        """One page and the total. `sort_key` is `discovered_at` or `authority_due_at`, else
        `INVALID_SORT_KEY`; ties are broken by the incident number."""
        ...

    async def close_incident(
        self,
        incident_id: UUID,
        *,
        root_cause: str,
        fix: str,
        not_breach_justification: str | None,
        closed_at: datetime,
        closed_by: UUID,
    ) -> None:
        """Set the status `closed` with the root cause, the fix, the justification (None leaves
        it empty) and `closed_at/by`. The database refuses any later change of the row."""
        ...


class IncidentDeadlineRepository(Protocol):
    """The countdown flags of `incidents.flag_deadlines` (incidents.md §7; story 23-7)."""

    async def list_deadline_candidates(
        self, now: datetime, limit: int
    ) -> Sequence[DeadlineCandidate]:
        """Incidents not closed, without `authority_notified_at`, not classified
        `not_personal_data_breach`, whose 75 % point or deadline is reached at `now` with the
        matching flag unset; oldest deadline first."""
        ...

    async def mark_deadline(
        self,
        incident_id: UUID,
        *,
        alerted_75_at: datetime | None,
        overdue_alerted_at: datetime | None,
    ) -> bool:
        """Set the given flags in one UPDATE whose WHERE repeats the candidate conditions and
        requires each flag it sets to be unset. False when the incident no longer qualifies
        (closed, authority notified or flagged since): the caller sends no alert."""
        ...


class NoticeRecipientRepository(Protocol):
    """The D-27 erasure of notice recipients (incidents.md §2.3; SPEC DEC-I1; story 23-7)."""

    async def erase_recipients(self, closed_before: datetime, limit: int) -> int:
        """Empty `user_ids` of up to `limit` notices that still hold ids and whose incident was
        closed before `closed_before`; `recipients_count` stays. Returns the number erased."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
