from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.dto import DecisionOutcome, RequestDecisionDto
from app.modules.participations.application.operations.load_organized_event_operation import (
    load_organized_event,
)
from app.modules.participations.domain.enums import Decision, ParticipationStatus
from app.modules.participations.domain.events import join_request_declined_event
from app.modules.participations.domain.exceptions import (
    JoinRequestNotFoundError,
    JoinRequestNotPendingError,
)
from app.modules.participations.domain.interfaces.repositories import (
    ParticipationRepository,
    UnitOfWork,
)


class DeclineJoinRequestUseCase:
    """`participations_decline_join_request` (BRQ-05 S2 step 2, R15, 4.6 pending -> declined,
    4.7; BRQ-10 N2).

    Organizer only; no reason text (D-15). The clock is read once. Lock order as approve and
    cancel: the counter row, then the request, so a decision and the requester's cancel are
    serialized. An approved-while-full request is already decided: JOIN_REQUEST_NOT_PENDING.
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

    async def execute(
        self, user_id: UUID, event_id: UUID, participation_id: UUID
    ) -> RequestDecisionDto:
        now = self._clock()
        await load_organized_event(self._events, event_id, user_id)
        await self._participations.lock_counter(event_id)
        request = await self._participations.lock_participation(participation_id)
        if request is None or request.event_id != event_id or request.requested_at is None:
            raise JoinRequestNotFoundError
        if request.status is not ParticipationStatus.PENDING or request.decision is not None:
            raise JoinRequestNotPendingError
        declined = await self._participations.decide_request(
            request.id, decision=Decision.DECLINED, decided_by=user_id, now=now, seat=False
        )
        await self._outbox.emit(join_request_declined_event(declined, decided_at=now))
        await self._unit_of_work.commit()
        return RequestDecisionDto(
            participation_id=declined.id, outcome=DecisionOutcome.DECLINED, waitlist_position=None
        )
