from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.dto import MyParticipationDto
from app.modules.participations.application.operations.load_my_participation_operation import (
    load_my_participation,
)
from app.modules.participations.domain.enums import Decision, ParticipationStatus
from app.modules.participations.domain.events import join_request_cancelled_event
from app.modules.participations.domain.exceptions import (
    EventNotFoundError,
    JoinRequestNotFoundError,
    JoinRequestNotPendingError,
)
from app.modules.participations.domain.interfaces.repositories import (
    ParticipationRepository,
    UnitOfWork,
)


class CancelJoinRequestUseCase:
    """`participations_cancel_join_request` (BRQ-05 S2 step 3, R15, 4.6, AC15; BRQ-02 S8).

    Allowed in a restricted session (Q-PARTICIPATIONS-11). The clock is read once. Lock order as
    every seat change: the counter row, then the caller's latest participation, so a cancel and
    an Organizer decision on the same request are serialized. The caller's latest request moves
    `pending` -> `cancelled` and `join_request.cancelled` is written in the same transaction. No
    request on the event is JOIN_REQUEST_NOT_FOUND; a request already decided, expired or
    cancelled (an approved-while-full request included: it is left through the Waitlist) is
    JOIN_REQUEST_NOT_PENDING.
    """

    def __init__(
        self,
        participations: ParticipationRepository,
        events: EventReader,
        outbox: EventOutbox,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._participations = participations
        self._events = events
        self._outbox = outbox
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, event_id: UUID) -> MyParticipationDto:
        now = self._clock()
        event = await self._events.get_event(event_id)
        if event is None:
            raise EventNotFoundError
        await self._participations.lock_counter(event_id)
        latest = await self._participations.lock_latest_participation(event_id, user_id)
        if latest is None or latest.requested_at is None:
            raise JoinRequestNotFoundError
        if latest.status is not ParticipationStatus.PENDING or latest.decision is Decision.APPROVED:
            raise JoinRequestNotPendingError
        cancelled = await self._participations.cancel_request(latest.id, now)
        await self._outbox.emit(join_request_cancelled_event(cancelled, cancelled_at=now))
        state = await load_my_participation(self._participations, event, user_id, now)
        await self._unit_of_work.commit()
        return state
