from dataclasses import dataclass
from uuid import UUID

from app.common.contracts.event_facts import EventFacts, EventReader
from app.modules.attendances.domain.entities import AttendanceEventState
from app.modules.attendances.domain.exceptions import (
    AttendanceNotAvailableError,
    EventNotFoundError,
    NotEventOrganizerError,
)
from app.modules.attendances.domain.interfaces.repositories import AttendanceEventStateRepository

# Event states in which attendance runs (`_lifecycle.md` T11: completed at end + 24 h). A frozen
# event (draft, under_review, hidden) and a cancelled one have no attendance (BRQ-06 A9).
_ATTENDANCE_EVENT_STATES = frozenset({"published", "completed"})


@dataclass(frozen=True, slots=True)
class AttendanceEvent:
    facts: EventFacts
    state: AttendanceEventState


async def load_attendance_event(
    events: EventReader,
    states: AttendanceEventStateRepository,
    event_id: UUID,
    user_id: UUID | None,
) -> AttendanceEvent:
    """The event of an attendance operation, checked in this order: EVENT_NOT_FOUND,
    NOT_EVENT_ORGANIZER (Organizer operations; staff pass `user_id = None` and skip it), then
    ATTENDANCE_NOT_AVAILABLE when the event is not published or completed, is cancelled, or has
    no attendance state yet. The times are the live ones of `EventReader`."""
    facts = await events.get_event(event_id)
    if facts is None:
        raise EventNotFoundError
    if user_id is not None and facts.organizer_id != user_id:
        raise NotEventOrganizerError
    if facts.state not in _ATTENDANCE_EVENT_STATES or facts.cancelled_at is not None:
        raise AttendanceNotAvailableError
    state = await states.get(event_id)
    if state is None or state.cancelled_at is not None:
        raise AttendanceNotAvailableError
    return AttendanceEvent(facts=facts, state=state)
