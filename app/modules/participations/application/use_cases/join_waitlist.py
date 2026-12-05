from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.blocks import BlockReader
from app.common.contracts.eligibility import ParticipantEligibilityReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_join_rights import EventJoinRightReader, PrivateLinkUseService
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.dto import MyParticipationDto
from app.modules.participations.application.operations.check_join_operation import (
    check_join,
    record_private_link_use,
)
from app.modules.participations.application.operations.load_my_participation_operation import (
    load_my_participation,
)
from app.modules.participations.domain.entities import WaitingEntry
from app.modules.participations.domain.enums import ParticipationStatus
from app.modules.participations.domain.events import waitlist_joined_event
from app.modules.participations.domain.exceptions import (
    AlreadyParticipatingError,
    AlreadyWaitlistedError,
    EventNotFoundError,
    EventNotFullError,
    WaitlistRequiresRequestError,
)
from app.modules.participations.domain.interfaces.repositories import (
    ParticipationRepository,
    UnitOfWork,
)
from app.modules.participations.domain.rules.join_rules import JoinMode

_ORGANIZER_ONLY_STATES = frozenset({"draft", "under_review"})
_ACTIVE = frozenset({ParticipationStatus.GOING, ParticipationStatus.PENDING})


class JoinWaitlistUseCase:
    """`participations_join_waitlist` (BRQ-05 S3 step 1, R4, 4.6, 4.7; BRQ-07 A4, A8, R11;
    BRQ-12 4.7).

    The clock is read once. Lock order as join: the counter row, then the caller's latest
    participation, then the private link. Only an Open event with no free seat and a user who
    could otherwise join instantly gets a `waiting` entry; an Approval event or a restricted user
    is WAITLIST_REQUIRES_REQUEST (Q-PARTICIPATIONS-9). The rules come from the one evaluator.
    A going or pending relation is ALREADY_PARTICIPATING; an existing entry ALREADY_WAITLISTED.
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
            raise AlreadyParticipatingError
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
        if check.verdict.mode is not JoinMode.INSTANT:
            raise WaitlistRequiresRequestError
        if not check.verdict.full:
            raise EventNotFullError

        await record_private_link_use(
            self._private_links, self._session, check.right, event_id, user_id
        )
        entry = WaitingEntry(
            id=uuid4(),
            event_id=event_id,
            user_id=user_id,
            participation_id=None,
            is_priority=False,
            created_at=now,
            position=0,  # derived on read
        )
        await self._participations.add_waiting_entry(entry)
        await self._outbox.emit(waitlist_joined_event(entry))
        state = await load_my_participation(self._participations, event, user_id, now)
        await self._unit_of_work.commit()
        return state
