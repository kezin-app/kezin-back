"""INTERIM (epic 14): stands in for attendances `AttendanceRecordReader` until the attendances
epic.

No attendance record exists yet: nothing is recorded and every event is still `pending`.
"""

from collections.abc import Mapping, Sequence
from uuid import UUID

from app.common.contracts.attendance_records import RecordingStatus


class NoAttendanceRecordReader:
    """INTERIM (epic 14): stands in for attendances `AttendanceRecordReader` until the
    attendances epic."""

    async def has_participant_record(self, event_id: UUID) -> bool:
        return False

    async def get_recording_statuses(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, RecordingStatus]:
        return {event_id: RecordingStatus.PENDING for event_id in event_ids}

    async def get_user_records(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, bool]:
        return {event_id: False for event_id in event_ids}
