from __future__ import annotations

from datetime import datetime
from typing import Any, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.contracts.attendance_records import RecordingStatus
from app.modules.attendances.application.dto import (
    MyAttendanceDto,
    QrCodeDto,
    RecordInfoDto,
    ScanOutcomeDto,
    ScanResult,
    SubmitScanCommand,
    SummaryDto,
)
from app.modules.attendances.domain.enums import AttendanceMethod
from app.modules.attendances.domain.rules.windows import CheckOffPhase, QrState

# Contract schemas of attendances.yaml; class names match the component names. The API spells
# the methods as stored (`checkoff`); only the event payload says `check_off` (D-ATT-3).

# Stable order of the methods in a response (a set in the contract).
_METHOD_ORDER = tuple(AttendanceMethod)


def _ordered_methods(methods: frozenset[AttendanceMethod]) -> list[AttendanceMethod]:
    return [method for method in _METHOD_ORDER if method in methods]


class AttendanceQrCodeResponse(BaseModel):
    """Organizer's QR check-in code. Trace BRQ-06 S1, R2."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=16, max_length=256)
    valid_from: datetime
    valid_to: datetime
    state: QrState
    participant_records_count: int = Field(..., ge=0)
    participants_count: int = Field(..., ge=0)

    @classmethod
    def from_dto(cls, dto: QrCodeDto) -> Self:
        return cls(
            token=dto.token,
            valid_from=dto.valid_from,
            valid_to=dto.valid_to,
            state=dto.state,
            participant_records_count=dto.participant_records_count,
            participants_count=dto.participants_count,
        )


class AttendanceRecordInfo(BaseModel):
    """One Attendance Record. Trace BRQ-06 4.7."""

    model_config = ConfigDict(extra="forbid")

    methods: list[AttendanceMethod] = Field(
        ..., min_length=1, json_schema_extra={"uniqueItems": True}
    )
    recorded_at: datetime

    @classmethod
    def from_dto(cls, dto: RecordInfoDto) -> Self:
        return cls(methods=_ordered_methods(dto.methods), recorded_at=dto.recorded_at)


class AttendanceScanRequest(BaseModel):
    """A scan of the event QR. No location fields by design (BRQ-06 4.9)."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=16, max_length=256)
    join_and_check_in: bool = Field(
        default=False,
        description="True after the user confirmed «Записаться и отметиться» (BRQ-05 A13).",
    )

    def to_command(self) -> SubmitScanCommand:
        return SubmitScanCommand(token=self.token, join_and_check_in=self.join_and_check_in)


class AttendanceScanResponse(BaseModel):
    """Scan outcome; `record` is null when result = join_available. Trace BRQ-06 S1, A2, A3;
    BRQ-05 A13."""

    model_config = ConfigDict(extra="forbid")

    result: ScanResult
    record: AttendanceRecordInfo | None

    @classmethod
    def from_dto(cls, dto: ScanOutcomeDto) -> Self:
        return cls(
            result=dto.result,
            record=None if dto.record is None else AttendanceRecordInfo.from_dto(dto.record),
        )


def scan_response_body(dto: ScanOutcomeDto) -> dict[str, Any]:
    """The JSON body stored for the idempotency replay and returned to the first request."""
    return AttendanceScanResponse.from_dto(dto).model_dump(mode="json")


class AttendanceQrWindow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valid_from: datetime
    valid_to: datetime


class AttendanceMeResponse(BaseModel):
    """The caller's own Attendance Record. Trace BRQ-06 S1 step 3."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    record: AttendanceRecordInfo | None
    qr_window: AttendanceQrWindow

    @classmethod
    def from_dto(cls, dto: MyAttendanceDto) -> Self:
        return cls(
            event_id=dto.event_id,
            record=None if dto.record is None else AttendanceRecordInfo.from_dto(dto.record),
            qr_window=AttendanceQrWindow(valid_from=dto.qr_valid_from, valid_to=dto.qr_valid_to),
        )


class AttendanceSummaryResponse(BaseModel):
    """Organizer attendance summary; never a percent. Trace BRQ-06 S2 step 2, R8, R11."""

    model_config = ConfigDict(extra="forbid")

    marked_count: int = Field(..., ge=0)
    total_count: int = Field(..., ge=0)
    phase: CheckOffPhase
    check_off_opens_at: datetime
    check_off_closes_at: datetime
    recording_status: RecordingStatus

    @classmethod
    def from_dto(cls, dto: SummaryDto) -> Self:
        return cls(
            marked_count=dto.marked_count,
            total_count=dto.total_count,
            phase=dto.phase,
            check_off_opens_at=dto.check_off_opens_at,
            check_off_closes_at=dto.check_off_closes_at,
            recording_status=dto.recording_status,
        )
