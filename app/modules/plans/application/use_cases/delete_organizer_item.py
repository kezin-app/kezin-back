from app.modules.plans.application.use_cases.upsert_organizer_item import OrganizerItemSource
from app.modules.plans.domain.enums import PlanItemRole
from app.modules.plans.domain.interfaces.repositories import PlanItemRepository


class DeleteOrganizerItemUseCase:
    """`events.event.deleted` → remove the Organizer's item of a returned draft that was never
    published (`plans.md` §6.2, Q-PLANS-3; AD-16 T12).

    Writes: the organizer item (locked, then deleted). An item already written by a newer event
    of the same aggregate stays (AD-4 ordering guard).
    """

    def __init__(self, items: PlanItemRepository) -> None:
        self._items = items

    async def execute(self, source: OrganizerItemSource) -> bool:
        existing = await self._items.get(
            source.organizer_id, source.event_id, PlanItemRole.ORGANIZER, for_update=True
        )
        if existing is None or existing.source_aggregate_seq >= source.aggregate_seq:
            return False
        return await self._items.delete(
            source.organizer_id, source.event_id, PlanItemRole.ORGANIZER
        )
