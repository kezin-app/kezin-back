from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.blocks import BlockReader
from app.common.contracts.eligibility import ParticipantEligibilityReader
from app.common.contracts.event_facts import EventFacts, EventReader
from app.common.contracts.event_join_rights import (
    EventJoinRightReader,
    JoinRight,
    PrivateLinkInvalid,
    PrivateLinkUseService,
)
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.dto import MyParticipationDto
from app.modules.participations.application.operations.load_my_participation_operation import (
    load_my_participation,
)
from app.modules.participations.application.operations.occupy_seat_operation import occupy_seat
from app.modules.participations.domain.entities import Participation
from app.modules.participations.domain.enums import JoinPath, ParticipationStatus
from app.modules.participations.domain.events import join_request_created_event
from app.modules.participations.domain.exceptions import (
    AlreadyWaitlistedError,
    EventFullError,
    EventNotFoundError,
    JoinRefusedError,
    PrivateLinkInvalidError,
)
from app.modules.participations.domain.interfaces.repositories import (
    ParticipationRepository,
    UnitOfWork,
)
from app.modules.participations.domain.rules.join_rules import (
    APPROVAL,
    PRIVATE,
    JoinFacts,
    JoinMode,
    JoinRefusal,
    evaluate_join,
)

_ORGANIZER_ONLY_STATES = frozenset({"draft", "under_review"})
_ACTIVE = frozenset({ParticipationStatus.GOING, ParticipationStatus.PENDING})
_NO_RIGHT = JoinRight(granted=False, via=None)

# The contract code of each refusal of the join rules (`participations.yaml` join_event).
_REFUSAL_CODE = {
    JoinRefusal.NOT_JOINABLE: "EVENT_NOT_JOINABLE",
    JoinRefusal.STARTED: "EVENT_ALREADY_STARTED",
    JoinRefusal.ORGANIZER: "ORGANIZER_CANNOT_JOIN",
    JoinRefusal.ACCOUNT_SUSPENDED: "ACCOUNT_SUSPENDED",
    JoinRefusal.PHONE_VERIFICATION_REQUIRED: "PHONE_VERIFICATION_REQUIRED",
    JoinRefusal.RISK_ACKNOWLEDGMENT_REQUIRED: "RISK_ACKNOWLEDGMENT_REQUIRED",
    JoinRefusal.RESTRICTION_NOT_MET: "EVENT_RESTRICTION_NOT_MET",
    JoinRefusal.GENDER_NOT_DECLARED: "GENDER_NOT_DECLARED",
    JoinRefusal.JOIN_RIGHT_REQUIRED: "PRIVATE_EVENT_JOIN_RIGHT_REQUIRED",
}


class JoinEventUseCase:
    """`participations_join_event` (BRQ-05 S1, S2 step 1, A2, A3, A4, R1, R2, R3, R15, AC1-AC4;
    BRQ-02 S3 step 2, AC6; BRQ-07 R3, R11, AC5; BRQ-12 4.7).

    The clock is read once. Lock order: the event counter row (`FOR UPDATE`), then the caller's
    latest participation row, then the private link (`PrivateLinkUseService`). Joins on one event
    are therefore serialized, so the seat check under the lock cannot overbook; the counter's
    CHECK is the last guard. An existing going or pending relation returns the current state.
    The rules come from the one evaluator (`evaluate_join`); an organizer block answers
    EVENT_NOT_FOUND. An Open event joins `going` on a free seat or refuses with EVENT_FULL; an
    Approval event, or an Open event for a restricted user, creates a `pending` request that
    takes no seat. A join right from a private link counts one link use in this transaction.
    """

    def __init__(
        self,
        session: AsyncSession,
        participations: ParticipationRepository,
        events: EventReader,
        eligibility: ParticipantEligibilityReader,
        blocks: BlockReader,
        join_rights: EventJoinRightReader,
        private_links: PrivateLinkUseService,
        outbox: EventOutbox,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._session = session
        self._participations = participations
        self._events = events
        self._eligibility = eligibility
        self._blocks = blocks
        self._join_rights = join_rights
        self._private_links = private_links
        self._outbox = outbox
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, event_id: UUID) -> MyParticipationDto:
        now = self._clock()
        event = await self._events.get_event(event_id)
        if event is None or (
            event.organizer_id != user_id and event.state in _ORGANIZER_ONLY_STATES
        ):
            raise EventNotFoundError
        counter = await self._participations.lock_counter(event_id)
        latest = await self._participations.lock_latest_participation(event_id, user_id)
        if latest is not None and latest.status in _ACTIVE:
            state = await load_my_participation(self._participations, event, user_id, now)
            await self._unit_of_work.commit()
            return state
        waiting = await self._participations.list_waiting_entries_of_user(user_id, [event_id])
        if event_id in waiting:
            raise AlreadyWaitlistedError

        restricted = bool(await self._participations.list_active_restrictions(user_id, now))
        right = _NO_RIGHT
        if event.type == PRIVATE:
            right = await self._join_rights.get_join_right(event_id, user_id)
        start_at = counter.start_at if counter is not None else event.start_at
        verdict = evaluate_join(
            JoinFacts(
                event=event,
                counter=counter,
                viewer_id=user_id,
                now=now,
                eligibility=await self._eligibility.get_eligibility(user_id, start_at.date()),
                restricted=restricted,
                blocked_by_organizer=await self._blocks.has_blocked(event.organizer_id, user_id),
                has_join_right=right.granted,
            )
        )
        if verdict.refusal is JoinRefusal.BLOCKED_BY_ORGANIZER:
            raise EventNotFoundError
        if verdict.refusal is not None:
            raise JoinRefusedError(_REFUSAL_CODE[verdict.refusal])
        if counter is None:  # evaluate_join refuses a missing counter; kept for the type checker
            raise JoinRefusedError(_REFUSAL_CODE[JoinRefusal.NOT_JOINABLE])
        if verdict.mode is JoinMode.INSTANT and verdict.full:
            raise EventFullError

        if right.via == "private_link":
            try:
                await self._private_links.record_join_use(self._session, event_id, user_id)
            except PrivateLinkInvalid as error:
                raise PrivateLinkInvalidError from error
        if verdict.mode is JoinMode.INSTANT:
            await occupy_seat(
                self._participations, self._outbox, counter, user_id, JoinPath.OPEN, now
            )
        else:
            await self._request(event, user_id, now, restricted=restricted)
        state = await load_my_participation(self._participations, event, user_id, now)
        await self._unit_of_work.commit()
        return state

    async def _request(
        self, event: EventFacts, user_id: UUID, now: datetime, *, restricted: bool
    ) -> None:
        request = Participation(
            id=uuid4(),
            event_id=event.event_id,
            user_id=user_id,
            status=ParticipationStatus.PENDING,
            join_path=JoinPath.APPROVAL,
            # A request on an Open event exists only because of the restriction (BRQ-05 A3).
            via_reliability_restriction=restricted and event.join_policy != APPROVAL,
            requested_at=now,
            decision=None,
            decided_by=None,
            decided_at=None,
            expiry_reason=None,
            joined_at=None,
            left_at=None,
            end_reason=None,
            late_withdrawal=False,
            created_at=now,
        )
        await self._participations.add_participation(request)
        await self._outbox.emit(
            join_request_created_event(
                request, event_title=event.title, organizer_id=event.organizer_id, created_at=now
            )
        )
