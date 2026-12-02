from uuid import UUID

from app.common.contracts.event_facts import EventFacts, EventReader
from app.modules.invitations.domain.exceptions import (
    EventNotFoundError,
    NotEventOrganizerError,
    PrivateLinkPublicEventError,
)


async def load_managed_event(events: EventReader, event_id: UUID, user_id: UUID) -> EventFacts:
    """The Private Event the caller organizes (BRQ-07 R11, AC14; BRQ-04 4.2).

    EVENT_NOT_FOUND, then NOT_EVENT_ORGANIZER, then PRIVATE_LINK_PUBLIC_EVENT.
    """
    event = await events.get_event(event_id)
    if event is None:
        raise EventNotFoundError
    if event.organizer_id != user_id:
        raise NotEventOrganizerError
    if event.type != "private":
        raise PrivateLinkPublicEventError
    return event
