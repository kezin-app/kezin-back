from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from app.common.contracts.attendance_records import RecordingStatus
from app.modules.attendances.domain.interfaces.repositories import AttendanceRecordRepository
from app.modules.attendances.domain.rules.recording_status import recording_status_for


@dataclass(frozen=True, slots=True)
class RecordingOutcome:
    recording_status: RecordingStatus
    participant_user_ids: Sequence[UUID]


async def recompute_recording_status(
    records: AttendanceRecordRepository, event_id: UUID
) -> RecordingOutcome:
    """The event's status from its active participant records only (BRQ-06 R6, R11); used by
    the evaluation and, later, the staff correction. The caller holds the state row lock, so the
    records it reads are the ones the status is stored for."""
    participant_user_ids = await records.list_participant_user_ids(event_id)
    return RecordingOutcome(recording_status_for(participant_user_ids), participant_user_ids)
