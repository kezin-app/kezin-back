from uuid import UUID

from app.common.contracts.event_facts import EventFacts, EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.modules.invitations.domain.exceptions import EventNotFoundError
from app.modules.invitations.domain.rules.event_audience import may_see_for_sharing


async def load_shareable_event(
    events: EventReader, membership: EventMembershipReader, event_id: UUID, user_id: UUID
) -> EventFacts:
    """The event when the caller may see it for sharing, else EVENT_NOT_FOUND (no hint that a
    Private Event exists)."""
    event = await events.get_event(event_id)
    if event is None:
        raise EventNotFoundError
    is_member = event.organizer_id != user_id and await membership.is_joined(event_id, user_id)
    if not may_see_for_sharing(
        event_type=event.type,
        event_state=event.state,
        organizer_id=event.organizer_id,
        user_id=user_id,
        is_member=is_member,
    ):
        raise EventNotFoundError
    return event
