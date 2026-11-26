"""INTERIM (epic 3): stands in for attendances `AttendanceStatsReader` until the attendances
epic.

No attendance is recorded yet: zero events attended and no reputation.
"""

from collections.abc import Mapping, Sequence
from uuid import UUID

from app.common.contracts.attendance_stats import ProfileAttendanceStats

_NO_ATTENDANCE = ProfileAttendanceStats(
    events_attended=0,
    recorded_events_held=0,
    participant_records_on_held=0,
    confirmations_on_held=0,
    attendance_rate_percent=None,
)


class EmptyAttendanceStatsReader:
    """INTERIM (epic 3): stands in for attendances `AttendanceStatsReader` until the
    attendances epic."""

    async def get_profile_stats(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, ProfileAttendanceStats]:
        return {user_id: _NO_ATTENDANCE for user_id in user_ids}
