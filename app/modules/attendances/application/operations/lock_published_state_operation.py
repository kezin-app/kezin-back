from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.common.contracts.event_facts import EventFacts, EventReader
from app.modules.attendances.domain.entities import AttendanceEventState
from app.modules.attendances.domain.interfaces.repositories import AttendanceEventStateRepository


@dataclass(frozen=True, slots=True)
class LockedState:
    state: AttendanceEventState
    facts: EventFacts
    inserted: bool  # this transaction created the row, so no job was requested for its times


async def lock_published_state(
    states: AttendanceEventStateRepository, events: EventReader, event_id: UUID, now: datetime
) -> LockedState | None:
    """Locks the event's state row and returns it with the event as read under that lock.

    The row is taken through `insert_if_absent` first, so a delivery that runs while another
    subscriber's first insert is still uncommitted waits for that commit instead of missing the
    row (the subscribers of one event are not ordered with each other). A row is created only
    for an event `EventReader` shows as ever published (`first_published_at`): an edit or a
    cancellation under first review creates none. The event is read again after the lock, so
    the caller acts on facts committed before it. None when there is no row to act on.
    """
    facts = await events.get_event(event_id)
    if facts is None:
        return None
    inserted = False
    if facts.first_published_at is not None:
        inserted = await states.insert_if_absent(
            event_id=event_id,
            organizer_id=facts.organizer_id,
            start_at=facts.start_at,
            end_at=facts.end_at,
            now=now,
        )
    state = await states.get(event_id, for_update=True)
    if state is None:
        return None
    facts = await events.get_event(event_id)
    if facts is None:
        return None
    return LockedState(state, facts, inserted)
