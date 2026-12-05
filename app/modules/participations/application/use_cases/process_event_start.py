from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.operations.close_event_queue_operation import (
    close_event_queue,
)
from app.modules.participations.domain.enums import ExpiryReason
from app.modules.participations.domain.events import event_start_snapshotted_event
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository


class ProcessEventStartUseCase:
    """The jobs `participations.process_event_start` and `participations.sweep_event_starts`
    (BRQ-05 R3, A7; BRQ-06 R9; admin-surface CR 19).

    Under the counter lock, once per event: the pending requests expire and the Waitlist closes
    with reason `event_started`, the going count at start is stored, and
    `event.start_snapshotted` is emitted when the event is still published. It runs for a frozen
    event too, since expiry is time-based. A cancelled event, a start already processed, a start
    not yet reached, or a run scheduled for a start that has since moved is a no-op.
    """

    def __init__(
        self,
        participations: ParticipationRepository,
        events: EventReader,
        outbox: EventOutbox,
        clock: Clock = utc_now,
    ) -> None:
        self._participations = participations
        self._events = events
        self._outbox = outbox
        self._clock = clock

    async def execute(self, event_id: UUID, scheduled_start_at: datetime | None = None) -> bool:
        now = self._clock()
        counter = await self._participations.lock_counter(event_id)
        if (
            counter is None
            or counter.cancelled_at is not None
            or counter.start_processed_at is not None
            or now < counter.start_at
            or (scheduled_start_at is not None and scheduled_start_at != counter.start_at)
        ):
            return False
        await close_event_queue(
            self._participations, self._outbox, event_id, ExpiryReason.EVENT_STARTED, now
        )
        await self._participations.mark_start_processed(
            event_id, going_count_at_start=counter.going_count, now=now
        )
        facts = await self._events.get_event(event_id)
        if facts is not None and facts.state == "published":
            tallies = await self._participations.get_tallies([event_id])
            await self._outbox.emit(
                event_start_snapshotted_event(
                    event_id,
                    going_count=counter.going_count,
                    confirmed_count=tallies[event_id].confirmed_count,
                    capacity=counter.capacity,
                    snapshotted_at=now,
                )
            )
        return True
