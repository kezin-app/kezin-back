from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.common.contracts.attendance_records import RecordingStatus


@dataclass(frozen=True, slots=True)
class AttendanceEventState:
    """The module's copy of a published event: its times, recording status and job markers
    (attendances.md §2). The times are refreshed from `EventReader`, never from a payload."""

    event_id: UUID
    organizer_id: UUID
    start_at: datetime
    end_at: datetime
    qr_key_version: int
    recording_status: RecordingStatus
    confirmations_count: int | None
    author_record_created_at: datetime | None
    evaluated_at: datetime | None
    cancelled_at: datetime | None
    updated_at: datetime
