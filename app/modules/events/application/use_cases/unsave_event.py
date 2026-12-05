from uuid import UUID

from app.modules.events.domain.interfaces.repositories import EventRepository, UnitOfWork


class UnsaveEventUseCase:
    """`events_unsave_event` (events.yaml; Decision Q-SAVE; BRQ-03 S1.4).

    Always allowed: a cancelled, hidden or deleted event can be taken off the list, and removing
    a save that does not exist changes nothing.
    """

    def __init__(self, *, events: EventRepository, unit_of_work: UnitOfWork) -> None:
        self._events = events
        self._unit_of_work = unit_of_work

    async def execute(self, event_id: UUID, user_id: UUID) -> None:
        await self._events.remove_save(user_id, event_id)
        await self._unit_of_work.commit()
