from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.modules.attendances.application.dto import SummaryDto
from app.modules.attendances.application.operations.load_attendance_event_operation import (
    load_attendance_event,
)
from app.modules.attendances.domain.interfaces.repositories import (
    AttendanceEventStateRepository,
    AttendanceRecordRepository,
)
from app.modules.attendances.domain.rules.windows import (
    check_off_closes_at,
    check_off_opens_at,
    check_off_phase,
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
        start_at, end_at = event.facts.start_at, event.facts.end_at
        return SummaryDto(
            marked_count=await self._records.count_active(event_id, include_author=True),
            total_count=await self._memberships.count_joined(event_id) + 1,
            phase=check_off_phase(now, start_at=start_at, end_at=end_at),
            check_off_opens_at=check_off_opens_at(start_at),
            check_off_closes_at=check_off_closes_at(end_at),
            recording_status=event.state.recording_status,
        )
