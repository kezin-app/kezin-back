"""Attendance record port. Owner: attendances. Consumers: notifications, plans, events.

Events reads the recording status in the organizer view (BRQ-06 4.6). Until the attendances
epic, events binds it to an `INTERIM (epic 14)` adapter.
"""

from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Protocol
from uuid import UUID


class RecordingStatus(StrEnum):
    PENDING = "pending"
    RECORDED = "recorded"
    NOT_RECORDED = "not_recorded"


class AttendanceRecordReader(Protocol):
    async def has_participant_record(
        self, event_id: UUID
    ) -> bool: ...  # excludes the author record (BRQ-06 R11)

    async def get_recording_statuses(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, RecordingStatus]: ...

    async def get_user_records(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, bool]: ...
