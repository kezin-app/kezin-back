from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.dto import ReleaseDto
from app.modules.participations.application.operations.free_seat_operation import free_seat
from app.modules.participations.application.operations.load_organized_event_operation import (
    load_organized_event,
)
from app.modules.participations.application.operations.promote_waitlist_operation import (
    promote_waitlist,
)
from app.modules.participations.domain.enums import (
    ConfirmationStatus,
    EndReason,
    ParticipationStatus,
)
from app.modules.participations.domain.exceptions import (
    EventAlreadyStartedError,
    ReleaseNotYetAllowedError,
)
from app.modules.participations.domain.interfaces.repositories import (
    ParticipationRepository,
    UnitOfWork,
)
from app.modules.participations.domain.rules.confirmation_window import release_allowed_from


class ReleaseUnconfirmedUseCase:
    """`participations_release_unconfirmed` (BRQ-05 S4 step 3, R8, AC11).

    Organizer only, inside `[start - 2 h, start)` read from the locked counter row. Every going
    participant without a current confirmation (none or reset) becomes `left` with end reason
    `released`, never a late withdrawal; each emits `participation.ended`. The freed seats are
    promoted from the Waitlist in the same transaction by the job's routine, re-reading the
    counter under the same lock. Lock order: counter row, then participation rows by ascending
    id. No counter row yet means nobody is going: nothing to release.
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

    async def execute(self, user_id: UUID, event_id: UUID) -> ReleaseDto:
        now = self._clock()
        event = await load_organized_event(self._events, event_id, user_id)
        counter = await self._participations.lock_counter(event_id)
        start_at = counter.start_at if counter is not None else event.start_at
        if now >= start_at:
            raise EventAlreadyStartedError
        if now < release_allowed_from(start_at):
            raise ReleaseNotYetAllowedError(release_allowed_from(start_at))
        if counter is None:
            return ReleaseDto(released_count=0, promoted_count=0)
        unconfirmed = sorted(
            (
                row.participation_id
                for row in await self._participations.list_going(event_id)
                if row.confirmation is None
                or row.confirmation.status is not ConfirmationStatus.CONFIRMED
            ),
        )
        released = 0
        for participation_id in unconfirmed:
            participation = await self._participations.lock_participation(participation_id)
            if participation is None or participation.status is not ParticipationStatus.GOING:
                continue
            await free_seat(
                self._participations,
                self._outbox,
                counter,
                participation,
                EndReason.RELEASED,
                now,
            )
            released += 1
        promoted = 0
        if released:
            refreshed = await self._participations.lock_counter(event_id)
            if refreshed is not None:
                promoted = await promote_waitlist(
                    self._participations, self._outbox, refreshed, now
                )
        await self._unit_of_work.commit()
        return ReleaseDto(released_count=released, promoted_count=promoted)
