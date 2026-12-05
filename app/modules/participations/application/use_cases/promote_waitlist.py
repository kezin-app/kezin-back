from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.operations.promote_waitlist_operation import (
    promote_waitlist,
)
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository


class PromoteWaitlistUseCase:
    """The job `participations.promote_waitlist` (BRQ-05 S3, R4, A6, AC6, AC7; D-P4).

    Runs in the worker's transaction, which the worker commits. The counter row lock serializes
    the job with joins, leaves and other promotions of the event, so two runs never promote into
    the same seat. A missing counter, a frozen event or a started event is a no-op.
    """

    def __init__(
        self,
        participations: ParticipationRepository,
        outbox: EventOutbox,
        clock: Clock = utc_now,
    ) -> None:
        self._participations = participations
        self._outbox = outbox
        self._clock = clock

    async def execute(self, event_id: UUID) -> int:
        now = self._clock()
        counter = await self._participations.lock_counter(event_id)
        if counter is None:
            return 0
        return await promote_waitlist(self._participations, self._outbox, counter, now)
