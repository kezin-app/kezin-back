from uuid import UUID

from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.people import PersonReader
from app.modules.attendances.application.dto import StaffAttendanceDto
from app.modules.attendances.application.operations.load_attendance_event_operation import (
    load_attendance_event,
)
from app.modules.attendances.application.operations.load_staff_attendance_operation import (
    load_staff_attendance,
)
from app.modules.attendances.domain.interfaces.repositories import (
    AttendanceEventStateRepository,
    AttendanceRecordRepository,
)


class GetEventAttendanceUseCase:
    """`admin_attendances_get_event_attendance` (BRQ-13 S7 step 1, A20, A22, AC16; BRQ-06 4.6,
    4.7, A9). Roles: super_admin, admin, moderator, support (read-only).

    One clock read; EVENT_NOT_FOUND, then ATTENDANCE_NOT_AVAILABLE for an event that is not
    published or completed, is cancelled or has no attendance state; then the tab. Writes
    nothing: the event card already wrote the `event_view` access entry (D-ATT-38).
    """

    def __init__(
        self,
        states: AttendanceEventStateRepository,
        records: AttendanceRecordRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        people: PersonReader,
        clock: Clock = utc_now,
    ) -> None:
        self._states = states
        self._records = records
        self._events = events
        self._memberships = memberships
        self._people = people
        self._clock = clock

    async def execute(self, principal: StaffPrincipal, event_id: UUID) -> StaffAttendanceDto:
        now = self._clock()
        event = await load_attendance_event(self._events, self._states, event_id, None)
        return await load_staff_attendance(
            self._records,
            self._memberships,
            self._people,
            event.facts,
            event.state,
            principal.role,
            now,
        )
