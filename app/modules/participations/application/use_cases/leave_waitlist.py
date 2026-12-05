from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.dto import MyParticipationDto
from app.modules.participations.application.operations.load_my_participation_operation import (
    load_my_participation,
)
from app.modules.participations.domain.enums import WaitlistStatus
from app.modules.participations.domain.events import (
    join_request_cancelled_event,
    waitlist_left_event,
)
from app.modules.participations.domain.exceptions import EventNotFoundError, NotWaitlistedError
from app.modules.participations.domain.interfaces.repositories import (
    ParticipationRepository,
    UnitOfWork,
)


class LeaveWaitlistUseCase:
    """`participations_leave_waitlist` (BRQ-05 4.6 waiting -> left, 4.7).

    Allowed in a restricted session (Q-PARTICIPATIONS-11). The clock is read once. The counter
    row is locked first, so a leave and a promotion of the same entry are serialized. The
    caller's waiting entry moves to `left`; positions behind it move up (they are derived). A
    priority entry of a request approved while full also cancels that request, which is left
    through the Waitlist (Q-PARTICIPATIONS-4), and emits `join_request.cancelled`.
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
        entry = (await self._participations.list_waiting_entries_of_user(user_id, [event_id])).get(
            event_id
        )
        if entry is None:
            raise NotWaitlistedError
        await self._participations.close_waiting_entry(entry.id, WaitlistStatus.LEFT, now)
        await self._outbox.emit(waitlist_left_event(entry, left_at=now))
        if entry.participation_id is not None:
            cancelled = await self._participations.cancel_request(entry.participation_id, now)
            await self._outbox.emit(join_request_cancelled_event(cancelled, cancelled_at=now))
        state = await load_my_participation(self._participations, event, user_id, now)
        await self._unit_of_work.commit()
        return state
