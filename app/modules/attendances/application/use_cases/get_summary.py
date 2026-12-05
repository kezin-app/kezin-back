from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.modules.attendances.application.dto import SummaryDto
from app.modules.attendances.application.operations.load_attendance_event_operation import (
    load_attendance_event,
)
from app.modules.attendances.application.operations.summarize_attendance_operation import (
    summarize_attendance,
)
from app.modules.attendances.domain.interfaces.repositories import (
    AttendanceEventStateRepository,
    AttendanceRecordRepository,
)


class GetSummaryUseCase:
    """`attendances_get_summary` (BRQ-06 S2 step 2, S4 step 1, R3, R6, R8, R11, 4.6, AC9, AC14,
    AC15).

    Organizer only. N = records that are not removed, the Organizer's author record included once
    the start job created it; M = going participants plus the Organizer. The phase and the
    check-off window come from the live event times and one clock read; the recording status from
    the state row. Counts only, never a percent (R8). Read only.
    """

    def __init__(
        self,
        states: AttendanceEventStateRepository,
        records: AttendanceRecordRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        clock: Clock = utc_now,
    ) -> None:
        self._states = states
        self._records = records
        self._events = events
        self._memberships = memberships
        self._clock = clock

    async def execute(self, user_id: UUID, event_id: UUID) -> SummaryDto:
        now = self._clock()
        event = await load_attendance_event(self._events, self._states, event_id, user_id)
        return await summarize_attendance(
            self._records, self._memberships, event.facts, event.state.recording_status, now
        )
