"""The `INTERIM (epic 14)` adapters answer truthfully for modules that do not exist yet."""

import asyncio
from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.participation_terms import EventAudienceSnapshot
from app.modules.events.infrastructure.integrations.no_attendance_record_reader import (
    NoAttendanceRecordReader,
)
from app.modules.events.infrastructure.integrations.no_participation_terms_applier import (
    NoParticipationTermsApplier,
)


def run(awaitable: Any) -> Any:
    return asyncio.run(awaitable)


def test_participation_terms_write_nothing_and_snapshot_nobody() -> None:
    applier = NoParticipationTermsApplier()
    now = datetime.now(UTC)
    empty = EventAudienceSnapshot((), (), ())

    assert run(applier.apply_event_terms(cast(Any, None), uuid4(), uuid4(), 2, now, now, None)) == (
        empty
    )
    assert run(applier.set_joinable(cast(Any, None), uuid4(), False, "hidden")) == empty


def test_nobody_has_attendance_records() -> None:
    event_id, user_id = uuid4(), uuid4()
    attendances = NoAttendanceRecordReader()

    assert run(attendances.has_participant_record(event_id)) is False
    assert run(attendances.get_recording_statuses([event_id])) == {
        event_id: RecordingStatus.PENDING
    }
    assert run(attendances.get_user_records(user_id, [event_id])) == {event_id: False}
