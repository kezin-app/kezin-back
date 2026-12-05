from datetime import datetime
from uuid import UUID

from app.common.events.outbox import EventOutbox
from app.modules.participations.application.operations.close_event_queue_operation import (
    close_event_queue,
)
from app.modules.participations.domain.enums import ExpiryReason
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository


class CloseCancelledEventUseCase:
    """Reaction to `events.event.cancelled` (BRQ-05 A7). Joins are already frozen by
    `set_joinable(False)` in the cancel transaction; here, under the counter lock, the counter
    records the cancellation (so the start job no longer runs), the pending requests expire and
    the Waitlist closes with reason `event_cancelled`. Going participations stay: the event's
    own notice reaches them. An event never published has no counter row."""

    def __init__(self, participations: ParticipationRepository, outbox: EventOutbox) -> None:
        self._participations = participations
        self._outbox = outbox

    async def execute(self, event_id: UUID, cancelled_at: datetime) -> bool:
        counter = await self._participations.lock_counter(event_id)
        if counter is None:
            return False
        await self._participations.mark_counter_cancelled(event_id, cancelled_at)
        await close_event_queue(
            self._participations,
            self._outbox,
            event_id,
            ExpiryReason.EVENT_CANCELLED,
            cancelled_at,
        )
        return True
