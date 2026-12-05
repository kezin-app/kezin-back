from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.attendances.domain.entities import AttendanceEventState, AttendanceRecord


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


class AttendanceRecordRepository(Protocol):
    async def get_active(self, event_id: UUID, user_id: UUID) -> AttendanceRecord | None:
        """The person's record for the event that is not removed."""
        ...

    async def count_active(self, event_id: UUID, *, include_author: bool) -> int:
        """Records of the event that are not removed; the Organizer's author record counts only
        with `include_author` (BRQ-06 R11)."""
        ...
