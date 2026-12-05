from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.operations.free_seat_operation import free_seat
from app.modules.participations.domain.entities import EventCounter
from app.modules.participations.domain.enums import (
    Decision,
    EndReason,
    ParticipationStatus,
    WaitlistStatus,
)
from app.modules.participations.domain.events import (
    join_request_cancelled_event,
    waitlist_left_event,
)
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository


class WithdrawUserUseCase:
    """Removes a user from events after a ban, an account deletion request or a block
    (`participations.md` §6.2; BRQ-05 A11; BRQ-11 A9, R6; BRQ-02 S5; BRQ-13 A6, A7, AC7;
    Decisions Q-PARTICIPATIONS-11, D-15).

    In each affected event the going participation ends with `end_reason` (the seat is freed and
    the Waitlist promotion requested), an undecided request is cancelled and a waiting entry is
    left (a request approved while full is cancelled with its priority entry). Events already
    ended or cancelled keep their rows. With `organizer_id` (a block) only that organizer's
    events that have not started are touched: an event in progress keeps the user (BRQ-11 A9).

    The clock is read once. Counter rows are locked in ascending event id order, then the user's
    latest participation (writing-port rule 4). Runs in the subscriber's session; the platform
    commits it. Idempotent: a second delivery finds nothing left to withdraw.
    """

    def __init__(
        self,
        participations: ParticipationRepository,
        outbox: EventOutbox,
        clock: Clock = utc_now,
    ) -> None:
        self._participations = participations
        self._outbox = outbox
        self._clock = clock

    async def execute(
        self, user_id: UUID, end_reason: EndReason, *, organizer_id: UUID | None = None
    ) -> int:
        now = self._clock()
        candidates = await self._participations.list_counters_of_user_relations(
            user_id, now, organizer_id=organizer_id
        )
        withdrawn = 0
        for candidate in candidates:
            if organizer_id is not None and now >= candidate.start_at:
                continue
            counter = await self._participations.lock_counter(candidate.event_id)
            if counter is not None and await self._withdraw(counter, user_id, end_reason, now):
                withdrawn += 1
        return withdrawn

    async def _withdraw(
        self, counter: EventCounter, user_id: UUID, end_reason: EndReason, now: datetime
    ) -> bool:
        changed = False
        latest = await self._participations.lock_latest_participation(counter.event_id, user_id)
        if latest is not None and latest.status is ParticipationStatus.GOING:
            await free_seat(self._participations, self._outbox, counter, latest, end_reason, now)
            changed = True
        elif (
            latest is not None
            and latest.status is ParticipationStatus.PENDING
            and latest.decision is not Decision.APPROVED
        ):
            cancelled = await self._participations.cancel_request(latest.id, now)
            await self._outbox.emit(join_request_cancelled_event(cancelled, cancelled_at=now))
            changed = True
        entry = (
            await self._participations.list_waiting_entries_of_user(user_id, [counter.event_id])
        ).get(counter.event_id)
        if entry is not None:
            await self._participations.close_waiting_entry(entry.id, WaitlistStatus.LEFT, now)
            await self._outbox.emit(waitlist_left_event(entry, left_at=now))
            if entry.participation_id is not None:
                cancelled = await self._participations.cancel_request(entry.participation_id, now)
                await self._outbox.emit(join_request_cancelled_event(cancelled, cancelled_at=now))
            changed = True
        return changed
