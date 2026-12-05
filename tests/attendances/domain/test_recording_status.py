from uuid import uuid4

from app.common.contracts.attendance_records import RecordingStatus
from app.modules.attendances.domain.rules.recording_status import recording_status_for


def test_one_participant_record_makes_the_event_recorded() -> None:
    assert recording_status_for([uuid4()]) == RecordingStatus.RECORDED


def test_no_participant_record_leaves_the_event_not_recorded() -> None:
    assert recording_status_for([]) == RecordingStatus.NOT_RECORDED
