from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.common.contracts.attendance_records import RecordingStatus
from app.modules.attendances.domain.entities import (
    AttendanceEventState,
    AttendanceRecord,
    CorrectionLogEntry,
    LoggedCorrection,
)
from app.modules.attendances.domain.enums import AttendanceMethod


class AttendanceEventStateRepository(Protocol):
    async def insert_if_absent(
        self,
        *,
        event_id: UUID,
        organizer_id: UUID,
        start_at: datetime,
        end_at: datetime,
        now: datetime,
    ) -> bool:
        """Inserts a `pending` row; an existing row is left as it is. True when a row was
        inserted."""
        ...

    async def get(
        self, event_id: UUID, *, for_update: bool = False
    ) -> AttendanceEventState | None: ...

    async def set_times(
        self, event_id: UUID, *, start_at: datetime, end_at: datetime, now: datetime
    ) -> None: ...

    async def set_cancelled(self, event_id: UUID, *, cancelled_at: datetime, now: datetime) -> None:
        """Sets `cancelled_at` once; a row already cancelled keeps its first value."""
        ...

    async def mark_author_record_created(self, event_id: UUID, *, now: datetime) -> None:
        """Sets `author_record_created_at` once; a marked row keeps its first value."""
        ...

    async def mark_evaluated(
        self,
        event_id: UUID,
        *,
        recording_status: RecordingStatus,
        confirmations_count: int,
        now: datetime,
    ) -> None:
        """Stores the evaluation once (`evaluated_at` null); an evaluated row is left as it is."""
        ...

    async def set_recording_status(
        self, event_id: UUID, *, recording_status: RecordingStatus, now: datetime
    ) -> None:
        """Stores the status a staff correction recomputed (BRQ-13 A21); the caller holds the
        row lock."""
        ...

    async def list_author_record_due(
        self, *, start_from: datetime, start_to: datetime, limit: int
    ) -> Sequence[UUID]:
        """Not cancelled, no author record yet, `start_at` in [start_from, start_to]; oldest
        start first."""
        ...

    async def list_evaluation_due(
        self, *, end_from: datetime, end_to: datetime, limit: int
    ) -> Sequence[UUID]:
        """Not cancelled, not evaluated, `end_at` in [end_from, end_to]; oldest end first."""
        ...


class AttendanceRecordRepository(Protocol):
    async def insert_record(
        self,
        *,
        event_id: UUID,
        user_id: UUID,
        method: AttendanceMethod,
        created_by: UUID,
        now: datetime,
    ) -> AttendanceRecord | None:
        """Inserts a participant's active record with one method, `created_by` the actor (the
        participant for qr, the Organizer for checkoff, staff for moderator). None, and nothing
        written, when the person already has an active record for the event (the unique
        (event_id, user_id) guard)."""
        ...

    async def remove_record(self, record_id: UUID, *, now: datetime) -> AttendanceRecord | None:
        """Soft-removes the active record (`removed_at` = `now`) and returns it as removed. None,
        and nothing written, when the record is unknown or already removed."""
        ...

    async def list_active(self, event_id: UUID) -> Sequence[AttendanceRecord]:
        """The event's records that are not removed, the author record included, in user id
        order."""
        ...

    async def add_method(
        self, record_id: UUID, *, method: AttendanceMethod, now: datetime
    ) -> AttendanceRecord:
        """Adds `method` to the active record's set (no duplicate) and returns the record."""
        ...

    async def insert_author_record(
        self, *, event_id: UUID, organizer_id: UUID, now: datetime
    ) -> UUID | None:
        """Inserts the Organizer's active record (`is_author`, methods `[author]`). None, and
        nothing written, when the Organizer already has an active record for the event."""
        ...

    async def add_correction_log(self, entry: CorrectionLogEntry) -> None:
        """Appends one immutable log row. The log has no update or delete path (BRQ-13 R13);
        `tests/attendances/infrastructure/test_correction_log_immutability.py` fails if one appears."""
        ...

    async def list_correction_logs(self, event_id: UUID) -> Sequence[LoggedCorrection]:
        """Every log row of the event, oldest first (`created_at`, then id). Read only."""
        ...

    async def list_participant_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        """Users with an active record that is not the author record, in id order."""
        ...

    async def get_active(self, event_id: UUID, user_id: UUID) -> AttendanceRecord | None:
        """The person's record for the event that is not removed."""
        ...

    async def count_active(self, event_id: UUID, *, include_author: bool) -> int:
        """Records of the event that are not removed; the Organizer's author record counts only
        with `include_author` (BRQ-06 R11)."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
