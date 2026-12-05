from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.dto import MyParticipationDto
from app.modules.participations.application.operations.load_my_participation_operation import (
    load_my_participation,
)
from app.modules.participations.domain.enums import (
    ConfirmationSource,
    ConfirmationStatus,
    ParticipationStatus,
)
from app.modules.participations.domain.events import confirmation_confirmed_event
from app.modules.participations.domain.exceptions import (
    ConfirmationWindowClosedError,
    ConfirmationWindowNotOpenError,
    EventNotFoundError,
    NotParticipatingError,
)
from app.modules.participations.domain.interfaces.repositories import (
    ParticipationRepository,
    UnitOfWork,
)
from app.modules.participations.domain.rules.confirmation_window import confirmation_opens_at


class ConfirmAttendanceUseCase:
    """`participations_confirm_attendance` (BRQ-05 S4 steps 1-2, A8, A9, R7, R13, 4.6, 4.7, AC9,
    AC10; BRQ-08 S2 step 1, AC5).

    Only a going participant, inside `[start - 24 h, start)`; the start comes from the counter
    row that events keeps current (fallback: the event before its first publication). A reset
    confirmation is confirmed again the same way. Idempotent when already confirmed: no second
    `confirmation.confirmed`. The participation row is locked so a parallel leave cannot end it
    between the check and the write.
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
        latest = await self._participations.lock_latest_participation(event_id, user_id)
        if latest is None or latest.status is not ParticipationStatus.GOING:
            raise NotParticipatingError
        counter = await self._participations.get_counter(event_id)
        start_at = counter.start_at if counter is not None else event.start_at
        if now < confirmation_opens_at(start_at):
            raise ConfirmationWindowNotOpenError(confirmation_opens_at(start_at))
        if now >= start_at:
            raise ConfirmationWindowClosedError
        current = (await self._participations.get_confirmations([latest.id])).get(latest.id)
        if current is None or current.status is not ConfirmationStatus.CONFIRMED:
            confirmation = await self._participations.confirm_attendance(
                latest, source=ConfirmationSource.USER, now=now
            )
            await self._outbox.emit(confirmation_confirmed_event(latest, confirmation))
        state = await load_my_participation(self._participations, event, user_id, now)
        await self._unit_of_work.commit()
        return state
