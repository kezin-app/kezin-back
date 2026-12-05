from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.events.outbox import EventOutbox
from app.modules.attendances.domain.entities import CorrectionLogEntry
from app.modules.attendances.domain.enums import (
    AttendanceMethod,
    CorrectionAction,
    CorrectionActorKind,
)
from app.modules.attendances.domain.events import record_created_event
from app.modules.attendances.domain.interfaces.repositories import (
    AttendanceEventStateRepository,
    AttendanceRecordRepository,
)
from app.modules.attendances.domain.rules.recording_schedule import author_record_due


class CreateAuthorRecordUseCase:
    """The jobs `attendances.create_author_record` (at start) and `attendances.sweep`: the
    Organizer gets their record with method `author` (BRQ-06 R11; attendances.md §7).

    Write order: clock once → lock the state row (`FOR UPDATE`) → stop when there is no row, the
    row is cancelled or the author record is already marked → `EventReader.get_event` (fire-time
    check, `_lifecycle.md` rule 4): stop unless the event is `published`, not cancelled, its
    `start_at` equals the scheduled time (when the run was scheduled) and the start is reached →
    insert the record (none when the Organizer already has one) → log row (actor kind `system`)
    and `attendances.record.created` for an inserted record → mark `author_record_created_at`.
    A frozen event gets no record; its resume requests the job again. The worker commits.
    """

    def __init__(
        self,
        states: AttendanceEventStateRepository,
        records: AttendanceRecordRepository,
        events: EventReader,
        outbox: EventOutbox,
        clock: Clock = utc_now,
    ) -> None:
        self._states = states
        self._records = records
        self._events = events
        self._outbox = outbox
        self._clock = clock

    async def execute(self, event_id: UUID, scheduled_start_at: datetime | None = None) -> bool:
        """True when the author record was created (or found) and marked now."""
        now = self._clock()
        state = await self._states.get(event_id, for_update=True)
        if state is None or state.cancelled_at is not None:
            return False
        if state.author_record_created_at is not None:
            return False
        facts = await self._events.get_event(event_id)
        if (
            facts is None
            or facts.state != "published"
            or facts.cancelled_at is not None
            or (scheduled_start_at is not None and facts.start_at != scheduled_start_at)
            or not author_record_due(facts.start_at, now)
        ):
            return False
        record_id = await self._records.insert_author_record(
            event_id=event_id, organizer_id=state.organizer_id, now=now
        )
        if record_id is not None:
            await self._records.add_correction_log(
                CorrectionLogEntry(
                    record_id=record_id,
                    event_id=event_id,
                    user_id=state.organizer_id,
                    actor_id=state.organizer_id,
                    actor_kind=CorrectionActorKind.SYSTEM,
                    action=CorrectionAction.ADD,
                    method=AttendanceMethod.AUTHOR,
                    created_at=now,
                )
            )
            await self._outbox.emit(
                record_created_event(
                    record_id=record_id,
                    event_id=event_id,
                    user_id=state.organizer_id,
                    methods=[AttendanceMethod.AUTHOR],
                    is_author=True,
                    created_at=now,
                )
            )
        await self._states.mark_author_record_created(event_id, now=now)
        return True
