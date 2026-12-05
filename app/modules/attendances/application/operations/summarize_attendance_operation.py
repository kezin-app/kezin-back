from datetime import datetime

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.event_facts import EventFacts
from app.common.contracts.event_membership import EventMembershipReader
from app.modules.attendances.application.dto import SummaryDto
from app.modules.attendances.domain.interfaces.repositories import AttendanceRecordRepository
from app.modules.attendances.domain.rules.windows import (
    check_off_closes_at,
    check_off_opens_at,
    check_off_phase,
)


async def summarize_attendance(
    records: AttendanceRecordRepository,
    memberships: EventMembershipReader,
    facts: EventFacts,
    recording_status: RecordingStatus,
    now: datetime,
) -> SummaryDto:
    """The Organizer's counters (BRQ-06 S2 step 2, R8, R11, AC14, AC15): N = records that are not
    removed, the author record included once the start job created it; M = going participants
    plus the Organizer. The phase and window come from the live event times and the caller's
    clock read; the recording status from the state row. Counts only, never a percent."""
    start_at, end_at = facts.start_at, facts.end_at
    return SummaryDto(
        marked_count=await records.count_active(facts.event_id, include_author=True),
        total_count=await memberships.count_joined(facts.event_id) + 1,
        phase=check_off_phase(now, start_at=start_at, end_at=end_at),
        check_off_opens_at=check_off_opens_at(start_at),
        check_off_closes_at=check_off_closes_at(end_at),
        recording_status=recording_status,
    )
