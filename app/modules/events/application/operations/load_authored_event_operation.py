from uuid import UUID

from app.modules.events.domain.entities import Event
from app.modules.events.domain.exceptions import EventActionForbiddenError, EventNotFoundError
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository


async def load_authored_event(
    event_id: UUID, organizer_id: UUID, *, repository: EventLifecycleRepository
) -> Event:
    """Reads the event with the `events` row lock and checks the caller is its organizer.

    The lock is the first one of the transaction (`_ports.md` lock order); a deleted event is
    not found.
    """
    event = await repository.get_event(event_id, for_update=True)
    if event is None:
        raise EventNotFoundError
    if event.organizer_id != organizer_id:
        raise EventActionForbiddenError
    return event
