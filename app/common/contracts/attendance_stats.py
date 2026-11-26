"""Attendance statistics port. Owner: attendances. Consumers: users (profile stats), events.

Until the attendances epic, users binds it to an interim adapter with no attendance.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class ProfileAttendanceStats:
    events_attended: int
    recorded_events_held: int
    participant_records_on_held: int
    confirmations_on_held: int
    attendance_rate_percent: int | None  # None when recorded_events_held < 3 or no confirmations


class AttendanceStatsReader(Protocol):
    async def get_profile_stats(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, ProfileAttendanceStats]: ...
