from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.common.contracts.attendance_records import RecordingStatus
from app.modules.attendances.domain.enums import (
    AttendanceMethod,
    CorrectionAction,
    CorrectionActorKind,
)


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


@dataclass(frozen=True, slots=True)
class CorrectionLogEntry:
    """One row of `attendance_correction_logs` (attendances.md §2); rows are never changed."""

    record_id: UUID
    event_id: UUID
    user_id: UUID
    actor_id: UUID
    actor_kind: CorrectionActorKind
    action: CorrectionAction
    method: AttendanceMethod
    created_at: datetime
    reason: str | None = None
    case_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class AttendanceRecord:
    """One Attendance Record (attendances.md §2): one active row per person per event, its
    methods a set. No location (BRQ-06 4.9)."""

    id: UUID
    event_id: UUID
    user_id: UUID
    is_author: bool
    methods: frozenset[AttendanceMethod]
    created_at: datetime
    created_by: UUID
    removed_at: datetime | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class LoggedCorrection:
    """A stored log row with its id, as the staff Attendance tab lists it."""

    id: UUID
    entry: CorrectionLogEntry
