"""INTERIM (epic 22): stands in for attendances `AttendanceMetricsReader` until the attendances
epic (attendances story 7 deletes this adapter and rebinds the port).

No attendance is recorded yet: no event has metrics and every week counts zero.
"""

from collections.abc import Sequence
from datetime import date, datetime

from app.common.contracts.attendance_metrics import EventAttendanceMetrics


class EmptyAttendanceMetricsReader:
    """INTERIM (epic 22): stands in for attendances `AttendanceMetricsReader`."""

    async def weekly_attended_participations(self, week_start: date) -> int:
        return 0

    async def list_event_metrics(
        self, start_from: datetime, start_to: datetime
    ) -> Sequence[EventAttendanceMetrics]:
        return ()
