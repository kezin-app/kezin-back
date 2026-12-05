from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.blocks import BlockReader
from app.common.contracts.eligibility import ParticipantEligibilityReader
from app.common.contracts.event_facts import EventFacts, EventReader
from app.common.contracts.event_join_rights import EventJoinRightReader, PrivateLinkUseService
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.dto import MyParticipationDto
from app.modules.participations.application.operations.check_join_operation import (
    REFUSAL_CODE,
    check_join,
    record_private_link_use,
)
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
)
from app.modules.participations.domain.interfaces.repositories import (
    ParticipationRepository,
    UnitOfWork,
)
from app.modules.participations.domain.rules.join_rules import APPROVAL, JoinMode, JoinRefusal

_ORGANIZER_ONLY_STATES = frozenset({"draft", "under_review"})
_ACTIVE = frozenset({ParticipationStatus.GOING, ParticipationStatus.PENDING})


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

        check = await check_join(
            self._participations,
            self._eligibility,
            self._blocks,
            self._join_rights,
            event,
            counter,
            user_id,
            now,
        )
        verdict = check.verdict
        if counter is None:  # evaluate_join refuses a missing counter; kept for the type checker
            raise JoinRefusedError(REFUSAL_CODE[JoinRefusal.NOT_JOINABLE])
        if verdict.mode is JoinMode.INSTANT and verdict.full:
            raise EventFullError

        await record_private_link_use(
            self._private_links, self._session, check.right, event_id, user_id
        )
        if verdict.mode is JoinMode.INSTANT:
            await occupy_seat(
                self._participations, self._outbox, counter, user_id, JoinPath.OPEN, now
            )
        else:
            await self._request(event, user_id, now, restricted=check.restricted)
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
