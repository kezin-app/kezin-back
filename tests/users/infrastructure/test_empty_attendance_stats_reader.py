import asyncio
from uuid import uuid4

from app.common.contracts.attendance_stats import ProfileAttendanceStats
from app.modules.users.infrastructure.integrations.empty_attendance_stats_reader import (
    EmptyAttendanceStatsReader,
)


def test_every_requested_user_attended_nothing_and_has_no_reputation() -> None:
    user_ids = [uuid4(), uuid4()]

    stats = asyncio.run(EmptyAttendanceStatsReader().get_profile_stats(user_ids))

    assert stats == {
        user_id: ProfileAttendanceStats(0, 0, 0, 0, attendance_rate_percent=None)
        for user_id in user_ids
    }
