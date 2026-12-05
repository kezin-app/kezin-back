from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.common.contracts.attendance_records import RecordingStatus
from app.modules.attendances.domain.enums import AttendanceMethod
from app.modules.attendances.domain.rules.windows import CheckOffPhase, QrState


@dataclass(frozen=True, slots=True)
class QrCodeDto:
    token: str
    valid_from: datetime
    valid_to: datetime
    state: QrState
    participant_records_count: int
    participants_count: int


@dataclass(frozen=True, slots=True)
class RecordInfoDto:
    methods: frozenset[AttendanceMethod]
    recorded_at: datetime


@dataclass(frozen=True, slots=True)
class MyAttendanceDto:
    event_id: UUID
    record: RecordInfoDto | None
    qr_valid_from: datetime
    qr_valid_to: datetime


@dataclass(frozen=True, slots=True)
class SummaryDto:
    marked_count: int
    total_count: int
    phase: CheckOffPhase
    check_off_opens_at: datetime
    check_off_closes_at: datetime
    recording_status: RecordingStatus
