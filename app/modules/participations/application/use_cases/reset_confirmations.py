from datetime import datetime
from uuid import UUID

from app.common.events.outbox import EventOutbox
from app.modules.participations.domain.events import confirmation_reset_event
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository


class ResetConfirmationsUseCase:
    """Reaction to `events.event.changed` with a change of date, time, Event Location or Meeting
    Point (BRQ-05 A8, AC10): the confirmed attendance of every going participant becomes
    `reset`, so each confirms again inside the window, and `confirmation.reset` lists them. The
    copied times and the penalty-free leave were already set by `apply_event_terms` in the edit
    transaction. The counter lock serializes the reset with confirmations of the event."""

    def __init__(self, participations: ParticipationRepository, outbox: EventOutbox) -> None:
        self._participations = participations
        self._outbox = outbox

    async def execute(self, event_id: UUID, changed_at: datetime) -> int:
        if await self._participations.lock_counter(event_id) is None:
            return 0
        user_ids = tuple(await self._participations.reset_confirmations(event_id, changed_at))
        if user_ids:
            await self._outbox.emit(
                confirmation_reset_event(event_id, user_ids, reset_at=changed_at)
            )
        return len(user_ids)
