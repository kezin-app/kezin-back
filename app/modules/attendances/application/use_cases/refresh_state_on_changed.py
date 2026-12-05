from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.events.outbox import EventOutbox
from app.modules.attendances.application.operations.lock_published_state_operation import (
    lock_published_state,
)
from app.modules.attendances.application.operations.request_lifecycle_jobs_operation import (
    request_lifecycle_jobs,
)
from app.modules.attendances.domain.interfaces.repositories import AttendanceEventStateRepository


class RefreshStateOnChangedUseCase:
    """`events.event.changed` → the state takes the event's current times and both jobs are
    requested at them (BRQ-06 R2, R3; AD-16 T4).

    Write order: read the event, insert the state row when the event was ever published and
    the row is absent, lock it, read the event again; a cancelled state stops here; an event
    the reader shows cancelled gets `cancelled_at` and no job; unchanged times request nothing
    (the transaction that stored them requested their jobs); otherwise set the times and
    request both jobs. A row this delivery created (its `published` delivery has not
    committed yet) also gets both jobs. An edit under first review has no row and writes
    nothing. Times come from `EventReader`, never from the payload's `new` copy; the runs for
    the old times are no-ops at fire time. The worker commits.
    """

    def __init__(
        self,
        states: AttendanceEventStateRepository,
        events: EventReader,
        outbox: EventOutbox,
        clock: Clock = utc_now,
    ) -> None:
        self._states = states
        self._events = events
        self._outbox = outbox
        self._clock = clock

    async def execute(self, event_id: UUID) -> bool:
        """True when the times changed and the jobs were requested."""
        now = self._clock()
        locked = await lock_published_state(self._states, self._events, event_id, now)
        if locked is None:
            return False
        state, facts = locked.state, locked.facts
        if state.cancelled_at is not None:
            return False
        if facts.cancelled_at is not None:
            await self._states.set_cancelled(event_id, cancelled_at=facts.cancelled_at, now=now)
            return False
        moved = (state.start_at, state.end_at) != (facts.start_at, facts.end_at)
        if not moved and not locked.inserted:
            return False
        if moved:
            await self._states.set_times(
                event_id, start_at=facts.start_at, end_at=facts.end_at, now=now
            )
        await request_lifecycle_jobs(
            self._outbox, event_id, start_at=facts.start_at, end_at=facts.end_at
        )
        return True
