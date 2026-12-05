from uuid import UUID

from app.common.contracts.event_facts import EventFacts, EventReader
from app.modules.participations.domain.exceptions import (
    EventNotFoundError,
    NotEventOrganizerError,
)


async def load_organized_event(events: EventReader, event_id: UUID, user_id: UUID) -> EventFacts:
    """The event of an Organizer-only operation: EVENT_NOT_FOUND, then NOT_EVENT_ORGANIZER."""
    event = await events.get_event(event_id)
    if event is None:
        raise EventNotFoundError
    if event.organizer_id != user_id:
        raise NotEventOrganizerError
    return event
