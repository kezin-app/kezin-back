"""Attendance Rate, Fill Rate and Weekly Attended Participations of the Metrics screen, with the
BRQ-06 R7-R9 formulas unchanged (BRQ-13 S8 step 3, R14, A23, AC15, AC17, AC18; Decision
Q-ANALYTICS-3). Pure functions: the metric subscribers and the daily reconciliation use them."""

from collections.abc import Iterable, Sequence
from uuid import UUID

from app.modules.analytics.domain.entities import WeekEventCounts
from app.modules.analytics.domain.enums import MetricRecordingStatus


def rounded_percent(numerator: int, denominator: int) -> int | None:
    """`round(100 * numerator / denominator)` to a whole percent, half up; `None` for a
    denominator of 0 or less ("n/a", never 0 %)."""
    if denominator <= 0:
        return None
    return (200 * numerator + denominator) // (2 * denominator)


def participant_record_count(participant_user_ids: Iterable[UUID], organizer_id: UUID) -> int:
    """Participant records: the ids other than the Organizer's (BRQ-06 R8). The ids are counted
    and dropped; none is kept."""
    return sum(1 for user_id in set(participant_user_ids) if user_id != organizer_id)


def has_author_record(recording_status: MetricRecordingStatus) -> bool:
    """A recorded event holds the Organizer's automatic record (BRQ-06 R7, R11)."""
    return recording_status is MetricRecordingStatus.RECORDED


def attendance_rate_percent(
    recording_status: MetricRecordingStatus, participant_records: int, confirmations: int | None
) -> int | None:
    """Participant records ÷ Attendance Confirmations (BRQ-06 R8). `None` ("n/a") when the event
    is not recorded or has no confirmations (BRQ-06 AC18, BRQ-13 A23)."""
    if recording_status is not MetricRecordingStatus.RECORDED or confirmations is None:
        return None
    return rounded_percent(participant_records, confirmations)


def fill_rate_percent(participants_at_start: int | None, capacity: int) -> int | None:
    """Going participants at start (Organizer excluded) ÷ capacity (Organizer included), literally
    (BRQ-06 R9, BRQ-13 AC18: 8 of 10 is 80). `None` before the start snapshot."""
    if participants_at_start is None:
        return None
    return rounded_percent(participants_at_start, capacity)


def weekly_attended_participations(events: Sequence[WeekEventCounts]) -> int:
    """Σ participant records + count of Organizer records over the recorded events of the week
    (BRQ-06 R7, BRQ-13 AC15, AC17)."""
    return sum(
        event.participant_records + (1 if event.author_record else 0)
        for event in events
        if event.recording_status is MetricRecordingStatus.RECORDED
    )
