"""The `INTERIM (epic 14)` adapters answer truthfully for modules that do not exist yet."""

import asyncio
from typing import Any
from uuid import uuid4

from app.common.contracts.attendance_records import RecordingStatus
from app.modules.events.infrastructure.integrations.no_attendance_record_reader import (
    NoAttendanceRecordReader,
)


def run(awaitable: Any) -> Any:
    return asyncio.run(awaitable)


def test_nobody_has_attendance_records() -> None:
    event_id, user_id = uuid4(), uuid4()
    attendances = NoAttendanceRecordReader()

    assert run(attendances.has_participant_record(event_id)) is False
    assert run(attendances.get_recording_statuses([event_id])) == {
        event_id: RecordingStatus.PENDING
    }
    assert run(attendances.get_user_records(user_id, [event_id])) == {event_id: False}
