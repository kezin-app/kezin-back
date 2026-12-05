from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.plans.domain.entities import PlanItem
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
