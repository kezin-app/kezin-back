from datetime import datetime
from uuid import UUID, uuid4

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.dto import DecisionOutcome, RequestDecisionDto
from app.modules.participations.application.operations.load_organized_event_operation import (
    load_organized_event,
)
from app.modules.participations.domain.entities import EventCounter, Participation, WaitingEntry
from app.modules.participations.domain.enums import Decision, OverrideAction, ParticipationStatus
from app.modules.participations.domain.events import (
    join_request_approved_event,
    participation_joined_event,
)
from app.modules.participations.domain.exceptions import (
    EventAlreadyStartedError,
    EventNotJoinableError,
    JoinRequestNotFoundError,
    JoinRequestNotPendingError,
)
from app.modules.participations.domain.interfaces.repositories import (
    ParticipationRepository,
    UnitOfWork,
)


class ApproveJoinRequestUseCase:
    """`participations_approve_join_request` (BRQ-05 S2 step 2, A5, R2, R5, R15, 4.6, 4.7;
    BRQ-10 N2).

    Organizer only, before start. The clock is read once. Lock order: the counter row, then the
    request. A free participant seat: the request becomes `going` and `join_request.approved`
    (outcome going) and `participation.joined` (approved) are emitted. No free seat: the request
    stays `pending` with `decision = approved`, a priority Waitlist entry is created and only
    `join_request.approved` (outcome waitlisted) is emitted, never `waitlist.joined`
    (Q-PARTICIPATIONS-4, adversary F12). A request created because of the requester's
    reliability restriction is logged in `restriction_override_logs` (R5, Q-PARTICIPATIONS-2).
    A frozen event, or one with no counter row yet, is EVENT_NOT_JOINABLE.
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
        counter = await self._participations.lock_counter(event_id)
        request = await self._participations.lock_participation(participation_id)
        if request is None or request.event_id != event_id or request.requested_at is None:
            raise JoinRequestNotFoundError
        if request.status is not ParticipationStatus.PENDING or request.decision is not None:
            raise JoinRequestNotPendingError
        if counter is None:
            raise EventNotJoinableError
        if now >= counter.start_at:
            raise EventAlreadyStartedError
        if not counter.joinable:
            raise EventNotJoinableError

        if request.via_reliability_restriction:
            await self._participations.add_override_log(
                organizer_id=user_id,
                user_id=request.user_id,
                event_id=event_id,
                participation_id=request.id,
                action=OverrideAction.APPROVED_RESTRICTED_REQUEST,
                now=now,
            )
        if counter.is_full:
            result = await self._approve_to_waitlist(request, user_id, now)
        else:
            result = await self._approve_to_seat(counter, request, user_id, now)
        await self._unit_of_work.commit()
        return result

    async def _approve_to_seat(
        self, counter: EventCounter, request: Participation, user_id: UUID, now: datetime
    ) -> RequestDecisionDto:
        approved = await self._participations.decide_request(
            request.id, decision=Decision.APPROVED, decided_by=user_id, now=now, seat=True
        )
        await self._participations.add_going(counter.event_id)
        await self._outbox.emit(
            join_request_approved_event(
                approved, outcome=DecisionOutcome.GOING, waitlist_entry_id=None, decided_at=now
            )
        )
        await self._outbox.emit(
            participation_joined_event(approved, joined_at=now, event_start_at=counter.start_at)
        )
        return RequestDecisionDto(
            participation_id=approved.id, outcome=DecisionOutcome.GOING, waitlist_position=None
        )

    async def _approve_to_waitlist(
        self, request: Participation, user_id: UUID, now: datetime
    ) -> RequestDecisionDto:
        approved = await self._participations.decide_request(
            request.id, decision=Decision.APPROVED, decided_by=user_id, now=now, seat=False
        )
        entry = WaitingEntry(
            id=uuid4(),
            event_id=approved.event_id,
            user_id=approved.user_id,
            participation_id=approved.id,
            is_priority=True,
            created_at=now,
            position=0,  # derived on read
        )
        await self._participations.add_waiting_entry(entry)
        await self._outbox.emit(
            join_request_approved_event(
                approved,
                outcome=DecisionOutcome.WAITLISTED,
                waitlist_entry_id=entry.id,
                decided_at=now,
            )
        )
        placed = await self._participations.get_waiting_entry(approved.event_id, entry.id)
        return RequestDecisionDto(
            participation_id=approved.id,
            outcome=DecisionOutcome.WAITLISTED,
            waitlist_position=None if placed is None else placed.position,
        )
