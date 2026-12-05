from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.people import PersonRefValue
from app.common.pagination.schemas import PaginationMeta
from app.modules.attendances.domain.enums import (
    AttendanceMethod,
    CorrectionAction,
    CorrectionActorKind,
    StaffReadOnlyReason,
)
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


class ScanResult(StrEnum):
    CHECKED_IN = "checked_in"
    ALREADY_RECORDED = "already_recorded"
    JOIN_AVAILABLE = "join_available"
    JOINED_AND_CHECKED_IN = "joined_and_checked_in"


@dataclass(frozen=True, slots=True)
class SubmitScanCommand:
    """No location field by design (BRQ-06 4.9)."""

    token: str
    join_and_check_in: bool


@dataclass(frozen=True, slots=True)
class ScanOutcomeDto:
    result: ScanResult
    record: RecordInfoDto | None  # None for join_available


@dataclass(frozen=True, slots=True)
class RosterItemDto:
    """A «Кто был» row (BRQ-06 S2 step 1, R11): names and avatars only."""

    person: PersonRefValue
    is_organizer: bool
    attended: bool
    locked: bool
    methods: frozenset[AttendanceMethod]
    editable: bool


@dataclass(frozen=True, slots=True)
class RosterPageDto:
    items: tuple[RosterItemDto, ...]
    pagination: PaginationMeta


@dataclass(frozen=True, slots=True)
class CheckOffCommand:
    """The changes of «Кто был» "Done"; the request schema keeps the two lists disjoint."""

    mark_user_ids: tuple[UUID, ...]
    unmark_user_ids: tuple[UUID, ...]
    confirm_qr_removal: bool


@dataclass(frozen=True, slots=True)
class StaffRecordDto:
    """A record on the staff Attendance tab: methods, who created it and when (BRQ-13 S7)."""

    record_id: UUID
    methods: frozenset[AttendanceMethod]
    created_by: PersonRefValue
    created_by_kind: CorrectionActorKind
    created_at: datetime


@dataclass(frozen=True, slots=True)
class StaffCorrectionDto:
    """One immutable log row (BRQ-06 4.7 correction_log; BRQ-13 4.7 attendanceCorrection)."""

    correction_id: UUID
    action: CorrectionAction
    method: AttendanceMethod
    actor: PersonRefValue
    actor_kind: CorrectionActorKind
    reason: str | None
    case_id: UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class StaffParticipantRowDto:
    person: PersonRefValue
    record: StaffRecordDto | None
    corrections: tuple[StaffCorrectionDto, ...]


@dataclass(frozen=True, slots=True)
class StaffAttendanceDto:
    """The staff Attendance tab of an event (attendances.admin.yaml `AdminAttendanceResponse`)."""

    event_id: UUID
    recording_status: RecordingStatus
    window_closes_at: datetime
    editable: bool
    read_only_reason: StaffReadOnlyReason | None
    confirmations_count: int | None
    participant_records_count: int
    author: PersonRefValue
    author_record: StaffRecordDto | None
    participants: tuple[StaffParticipantRowDto, ...]


@dataclass(frozen=True, slots=True)
class CorrectionCommand:
    """A staff correction after the window; the reason is checked by the use case."""

    action: CorrectionAction
    user_id: UUID
    reason: str | None
    case_id: UUID | None
