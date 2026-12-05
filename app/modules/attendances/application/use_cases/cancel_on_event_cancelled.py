from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.modules.attendances.application.operations.lock_published_state_operation import (
    lock_published_state,
)
from app.modules.attendances.domain.interfaces.repositories import AttendanceEventStateRepository


class CancelOnEventCancelledUseCase:
    """`events.event.cancelled` → `cancelled_at` is set; the event is never evaluated and both
    jobs become no-ops at fire time (BRQ-06 A9; AD-16).

    Write order: read the event, insert the state row when the event was ever published and
    the row is absent, lock it, set `cancelled_at` once from the payload (the cancellation
    instant is the emitted fact, not a fire time). A cancellation under first review has no row
    and writes nothing. A second delivery keeps the first value. The worker commits.
    """

    def __init__(
        self, states: AttendanceEventStateRepository, events: EventReader, clock: Clock = utc_now
    ) -> None:
        self._states = states
        self._events = events
        self._clock = clock

    async def execute(self, event_id: UUID, cancelled_at: datetime) -> bool:
        """True when the state became cancelled."""
        now = self._clock()
        locked = await lock_published_state(self._states, self._events, event_id, now)
        if locked is None or locked.state.cancelled_at is not None:
            return False
        await self._states.set_cancelled(event_id, cancelled_at=cancelled_at, now=now)
        return True
