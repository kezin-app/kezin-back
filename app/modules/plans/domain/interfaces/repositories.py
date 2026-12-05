from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.plans.domain.entities import PlanItem, PlanReminder
from app.modules.plans.domain.enums import PlanItemRole, PlanSection


class PlanItemRepository(Protocol):
    """The My events read model; plans is its only writer. Stories 18-2 and 18-3 add the
    writes their subscribers need below the methods shared by both."""

    async def get(
        self, user_id: UUID, event_id: UUID, role: PlanItemRole, *, for_update: bool = False
    ) -> PlanItem | None: ...

    async def upsert(self, item: PlanItem) -> None:
        """Insert the item, or replace every column but `id` of the row with its key."""
        ...

    async def delete(self, user_id: UUID, event_id: UUID, role: PlanItemRole) -> bool: ...

    async def list_by_event(self, event_id: UUID) -> Sequence[PlanItem]: ...

    # Story 18-3: organizer-side projection and erasure cleanup.

    async def lock_event_items(self, event_id: UUID) -> None:
        """Take the transaction lock on the items of one event, so the organizer upsert and
        the event-wide writes (times, cancellation) of the same event never interleave
        (D-PLN-36)."""
        ...

    async def refresh_times_by_event(
        self, event_id: UUID, start_at: datetime, end_at: datetime, updated_at: datetime
    ) -> int:
        """Set `start_at` and `end_at` on every item of the event whose times differ; returns
        the number of rows changed. `source_aggregate_seq` is left as is: it orders the item's
        own source, not the event's (D-PLN-30)."""
        ...

    async def mark_cancelled_by_event(
        self, event_id: UUID, cancelled_at: datetime, updated_at: datetime
    ) -> int:
        """Set `cancelled_at` on every item of the event that has none; returns the count."""
        ...

    async def delete_by_user(self, user_id: UUID) -> int:
        """Delete every item of the user, any role; returns the count."""
        ...

    # Story 18-4: the My events list.

    async def list_for_user(
        self,
        user_id: UUID,
        section: PlanSection,
        now: datetime,
        *,
        descending: bool,
        offset: int,
        limit: int,
    ) -> tuple[Sequence[PlanItem], int]:
        """One page of the user's items of a section (`domain/rules/sections.py`: upcoming until
        the end, a cancelled event past from its start; past holds organizer and going items
        only), ordered by `start_at` then `event_id` and `role`, and the total of the section."""
        ...

    # Story 18-7: the My events tab badge.

    async def list_all_for_user(self, user_id: UUID) -> Sequence[PlanItem]:
        """Every item of the user, any role, section and relation, in no particular order."""
        ...


class PlanReminderRepository(Protocol):
    """The r24 and r2 reminders (`plans.md` §2, §3); plans is its only writer. Story 18-5
    schedules, moves and cancels them; story 18-6 adds the reads and writes of the send job and
    the sweep below."""

    async def list_by_user_event(
        self, user_id: UUID, event_id: UUID, *, for_update: bool = False
    ) -> Sequence[PlanReminder]:
        """Every reminder of one user and event, any status, oldest first."""
        ...

    async def add(self, reminder: PlanReminder) -> None: ...

    async def reschedule(
        self, reminder_id: UUID, fire_at: datetime, rescheduled_at: datetime
    ) -> bool:
        """Move a scheduled reminder; returns whether a scheduled row was moved."""
        ...

    async def cancel(self, reminder_ids: Sequence[UUID], cancelled_at: datetime) -> int:
        """Cancel the given reminders that are still scheduled; returns the count."""
        ...

    async def cancel_by_event(self, event_id: UUID, cancelled_at: datetime) -> int:
        """Cancel every scheduled reminder of the event; returns the count."""
        ...

    async def delete_by_user(self, user_id: UUID) -> int:
        """Delete every reminder of the user, any status; returns the count."""
        ...

    # Story 18-6: the send job and the sweep.

    async def get(self, reminder_id: UUID, *, for_update: bool = False) -> PlanReminder | None:
        """One reminder by id, any status; locked with `for_update`."""
        ...

    async def mark_sent(self, reminder_id: UUID, sent_at: datetime) -> bool:
        """Set a scheduled reminder `sent`; returns whether a scheduled row was changed."""
        ...

    async def cancel_overdue(self, fire_before: datetime, cancelled_at: datetime) -> int:
        """Cancel every scheduled reminder whose time is before `fire_before`; returns the
        count."""
        ...

    async def list_due(self, now: datetime, limit: int) -> Sequence[PlanReminder]:
        """Scheduled reminders whose time is at or before `now`, earliest first, at most
        `limit`."""
        ...
