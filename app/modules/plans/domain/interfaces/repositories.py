from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from app.modules.plans.domain.entities import PlanItem
from app.modules.plans.domain.enums import PlanItemRole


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

    # Story 18-2: participant-side projection.

    async def lock_participant_key(self, user_id: UUID, event_id: UUID) -> None:
        """Hold a transaction-scoped lock on the user's participant item of the event, taken
        even when no row exists yet, so deliveries for one key run one after another
        (D-PLN-24)."""
        ...
