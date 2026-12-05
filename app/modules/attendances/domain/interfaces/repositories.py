from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.attendances.domain.entities import AttendanceEventState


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
