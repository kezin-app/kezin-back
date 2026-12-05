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


class UpsertStateOnPublishedUseCase:
    """`events.event.published` (first publication or resume) → the event has a `pending`
    attendance state and both timed jobs are requested (BRQ-06 R2, R11, S4.1; AD-16 T1, T8).

    Write order: read the event, insert the state row when absent, lock it, read the event
    again under the lock; a cancelled state stops here; an event the reader shows cancelled
    gets `cancelled_at` and no job; otherwise refresh the times and request both jobs at them.
    Times come from `EventReader`, never from the payload. A resume keeps the recording status
    and the job markers; the jobs are idempotent on them, and a repeated request for the same
    times is dropped by the queueing lock while one is queued. The worker commits.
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
        """True when the jobs were requested."""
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
        if (state.start_at, state.end_at) != (facts.start_at, facts.end_at):
            await self._states.set_times(
                event_id, start_at=facts.start_at, end_at=facts.end_at, now=now
            )
        await request_lifecycle_jobs(
            self._outbox, event_id, start_at=facts.start_at, end_at=facts.end_at
        )
        return True
