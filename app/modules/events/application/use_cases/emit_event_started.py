from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.modules.events.domain.events import event_started_event
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository
from app.modules.events.domain.rules.lifecycle import is_start_due


class EmitEventStartedUseCase:
    """`events.event.started` for one event whose start came (`_lifecycle.md` T9; BRQ-06 R11,
    BRQ-05 A7, BRQ-07 R11). It re-reads the row with `FOR UPDATE SKIP LOCKED` and checks at fire
    time: published, start reached, not emitted yet; a frozen or cancelled event is skipped.
    `started_emitted_at` makes it emit once. The job's session commits.
    """

    def __init__(
        self, repository: EventLifecycleRepository, outbox: EventOutbox, clock: Clock = utc_now
    ) -> None:
        self._repository = repository
        self._outbox = outbox
        self._clock = clock

    async def execute(self, event_id: UUID) -> bool:
        """True when `events.event.started` was written."""
        now = self._clock()
        event = await self._repository.get_event(event_id, for_update=True, skip_locked=True)
        if event is None or not is_start_due(event, now):
            return False
        await self._repository.mark_started(event.id, now)
        await self._outbox.emit(event_started_event(event, started_at=now))
        return True
