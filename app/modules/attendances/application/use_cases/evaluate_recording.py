from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.events.outbox import EventOutbox
from app.modules.attendances.application.operations.recompute_recording_status_operation import (
    recompute_recording_status,
)
from app.modules.attendances.domain.events import event_evaluated_event
from app.modules.attendances.domain.interfaces.repositories import (
    AttendanceEventStateRepository,
    AttendanceRecordRepository,
)
from app.modules.attendances.domain.rules.recording_schedule import evaluation_due

_EVALUABLE_STATES = frozenset({"published", "completed"})


class EvaluateRecordingUseCase:
    """The jobs `attendances.evaluate_recording` (at end + 24 h) and `attendances.sweep`: the
    event becomes `recorded` or `not_recorded` (BRQ-06 S4 step 1, R6, R8, AC9).

    Write order: clock once → lock the state row (`FOR UPDATE`, so no check-off or scan changes
    the records being counted) → stop when there is no row, it is cancelled (A9) or already
    evaluated → `EventReader.get_event` (fire-time check): stop unless the state is `published`
    or `completed`, not cancelled, `end_at` equals the scheduled time (when the run was
    scheduled) and end + 24 h is reached → participant records (the author record never counts)
    → `EventMembershipReader.count_confirmations` (final: the confirmation window closed at
    start) → store status, snapshot and `evaluated_at` → emit `attendances.event.evaluated`.
    The worker commits.
    """

    def __init__(
        self,
        states: AttendanceEventStateRepository,
        records: AttendanceRecordRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        outbox: EventOutbox,
        clock: Clock = utc_now,
    ) -> None:
        self._states = states
        self._records = records
        self._events = events
        self._memberships = memberships
        self._outbox = outbox
        self._clock = clock

    async def execute(self, event_id: UUID, scheduled_end_at: datetime | None = None) -> bool:
        """True when the event was evaluated now."""
        now = self._clock()
        state = await self._states.get(event_id, for_update=True)
        if state is None or state.cancelled_at is not None or state.evaluated_at is not None:
            return False
        facts = await self._events.get_event(event_id)
        if (
            facts is None
            or facts.state not in _EVALUABLE_STATES
            or facts.cancelled_at is not None
            or (scheduled_end_at is not None and facts.end_at != scheduled_end_at)
            or not evaluation_due(facts.end_at, now)
        ):
            return False
        outcome = await recompute_recording_status(self._records, event_id)
        confirmations = await self._memberships.count_confirmations(event_id)
        await self._states.mark_evaluated(
            event_id,
            recording_status=outcome.recording_status,
            confirmations_count=confirmations,
            now=now,
        )
        await self._outbox.emit(
            event_evaluated_event(
                event_id=event_id,
                organizer_id=state.organizer_id,
                start_at=facts.start_at,
                recording_status=outcome.recording_status,
                participant_user_ids=outcome.participant_user_ids,
                confirmations_count=confirmations,
                evaluated_at=now,
            )
        )
        return True
