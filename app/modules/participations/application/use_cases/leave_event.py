from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.dto import MyParticipationDto
from app.modules.participations.application.operations.free_seat_operation import free_seat
from app.modules.participations.application.operations.load_my_participation_operation import (
    load_my_participation,
)
from app.modules.participations.domain.enums import EndReason, ParticipationStatus
from app.modules.participations.domain.exceptions import (
    EventAlreadyStartedError,
    EventNotFoundError,
    NotParticipatingError,
)
from app.modules.participations.domain.interfaces.repositories import (
    ParticipationRepository,
    UnitOfWork,
)
from app.modules.participations.domain.rules.confirmation_window import is_late_withdrawal


class LeaveEventUseCase:
    """`participations_leave_event` (BRQ-05 S5, A8, A11, R9, 4.6 going -> left, 4.7, AC12;
    BRQ-02 A5; BRQ-08 A4).

    Allowed in a restricted session (Q-PARTICIPATIONS-11). The clock is read once. Lock order:
    the counter row, then the caller's latest participation. `start_at` and
    `last_material_change_at` are read from the locked counter row, which events sets
    synchronously (D-P6, adversary F7): leaving `< 2 h` before start is a private late
    withdrawal unless the date, time or place changed within the last 24 h. Not allowed after
    start (Q-PARTICIPATIONS-5). The seat is freed and the Waitlist promotion requested in the
    same transaction (free-seat operation, D-P4).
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
        counter = await self._participations.lock_counter(event_id)
        latest = await self._participations.lock_latest_participation(event_id, user_id)
        if counter is None or latest is None or latest.status is not ParticipationStatus.GOING:
            raise NotParticipatingError
        if now >= counter.start_at:
            raise EventAlreadyStartedError
        await free_seat(
            self._participations,
            self._outbox,
            counter,
            latest,
            EndReason.SELF,
            now,
            late_withdrawal=is_late_withdrawal(
                now=now,
                start_at=counter.start_at,
                last_material_change_at=counter.last_material_change_at,
            ),
        )
        state = await load_my_participation(self._participations, event, user_id, now)
        await self._unit_of_work.commit()
        return state
