from datetime import datetime
from uuid import UUID

from app.common.events.outbox import EventOutbox
from app.modules.participations.domain.enums import ExpiryReason
from app.modules.participations.domain.events import (
    join_request_expired_event,
    waitlist_closed_event,
)
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository


async def close_event_queue(
    participations: ParticipationRepository,
    outbox: EventOutbox,
    event_id: UUID,
    reason: ExpiryReason,
    now: datetime,
) -> tuple[int, int]:
    """Expires the pending requests and closes the Waitlist of a started or cancelled event
    (BRQ-05 A7, R3); returns (expired requests, closed entries). The caller holds the counter
    lock.

    An undecided request emits `join_request.expired`. A request approved while full expires
    with its priority entry and emits only `waitlist.closed`, which carries its `request_id`
    (Q-PARTICIPATIONS-4), so requests and plans see one outcome per request.
    """
    expired = await participations.expire_pending_requests(event_id, reason, now)
    for request in expired:
        if request.decision is None:
            await outbox.emit(join_request_expired_event(request, reason=reason, expired_at=now))
    closed = await participations.close_waiting_entries(event_id, reason, now)
    for entry in closed:
        await outbox.emit(waitlist_closed_event(entry, reason=reason, closed_at=now))
    return len(expired), len(closed)
