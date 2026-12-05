"""The recording status of an event (attendances.md §3; BRQ-06 R6, S4 step 1, AC9)."""

from collections.abc import Collection
from uuid import UUID

from app.common.contracts.attendance_records import RecordingStatus


def recording_status_for(participant_user_ids: Collection[UUID]) -> RecordingStatus:
    """Recorded when at least one participant record exists. The caller passes participant
    records only: the Organizer's author record never makes an event recorded (R11)."""
    return RecordingStatus.RECORDED if participant_user_ids else RecordingStatus.NOT_RECORDED
