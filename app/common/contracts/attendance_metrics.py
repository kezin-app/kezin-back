"""Attendance metrics port. Owner: attendances. Consumer: analytics (daily reconciliation and
backfill; BRQ-06 R7, R8; BRQ-13 S8)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from app.common.contracts.attendance_records import RecordingStatus


@dataclass(frozen=True)
class EventAttendanceMetrics:
    event_id: UUID
    start_at: datetime
    recording_status: RecordingStatus
    participant_records: int
    confirmations: int | None
    attendance_rate_percent: int | None  # None = n/a


class AttendanceMetricsReader(Protocol):
    async def weekly_attended_participations(self, week_start: date) -> int: ...

    async def list_event_metrics(
        self, start_from: datetime, start_to: datetime
    ) -> Sequence[EventAttendanceMetrics]: ...
