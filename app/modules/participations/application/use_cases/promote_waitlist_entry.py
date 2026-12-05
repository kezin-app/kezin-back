from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.dto import PromotionDto
from app.modules.participations.application.operations.load_organized_event_operation import (
    load_organized_event,
)
from app.modules.participations.application.operations.promote_waitlist_operation import (
    promote_entry,
)
from app.modules.participations.domain.enums import JoinPath, OverrideAction
from app.modules.participations.domain.exceptions import (
    EventAlreadyStartedError,
    EventFullError,
    EventNotJoinableError,
    WaitlistEntryNotFoundError,
)
from app.modules.participations.domain.interfaces.repositories import (
    ParticipationRepository,
    UnitOfWork,
)


class PromoteWaitlistEntryUseCase:
    """`participations_promote_waitlist_entry` (BRQ-05 R2, R5, 4.6 waiting -> going; BRQ-10 N3).

    Organizer only, before start. The clock is read once. Under the counter row lock the chosen
    waiting entry takes a free participant seat (never overbooks, R2) through the shared
    promotion routine, which emits `waitlist.promoted` and `participation.joined`. An entry that
    is not first in line is logged in `restriction_override_logs` as `promoted_out_of_order`
    (R5, Q-PARTICIPATIONS-2). A frozen event is EVENT_NOT_JOINABLE, as for approve.
    """

    def __init__(
        self,
        participations: ParticipationRepository,
        events: EventReader,
        people: PersonReader,
        outbox: EventOutbox,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._participations = participations
        self._events = events
        self._people = people
        self._outbox = outbox
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, event_id: UUID, entry_id: UUID) -> PromotionDto:
        now = self._clock()
        await load_organized_event(self._events, event_id, user_id)
        counter = await self._participations.lock_counter(event_id)
        entry = await self._participations.get_waiting_entry(event_id, entry_id)
        if counter is None or entry is None:
            raise WaitlistEntryNotFoundError
        if now >= counter.start_at:
            raise EventAlreadyStartedError
        if not counter.joinable:
            raise EventNotJoinableError
        if counter.is_full:
            raise EventFullError(offer_waitlist=False)

        participation = await promote_entry(
            self._participations, self._outbox, counter, entry, JoinPath.ORGANIZER_PROMOTION, now
        )
        if entry.position > 1:
            await self._participations.add_override_log(
                organizer_id=user_id,
                user_id=entry.user_id,
                event_id=event_id,
                participation_id=participation.id,
                action=OverrideAction.PROMOTED_OUT_OF_ORDER,
                now=now,
            )
        people = await self._people.get_person_refs([entry.user_id])
        await self._unit_of_work.commit()
        return PromotionDto(participation_id=participation.id, person=people[entry.user_id])
