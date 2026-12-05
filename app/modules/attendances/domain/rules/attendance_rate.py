"""Attendance Rate (BRQ-06 R8, AC9, AC11; BRQ-02 R3, AC3, AC4).

Participant records divided by Attendance Confirmations, rounded to a whole percent (half up).
The Organizer's automatic record is never counted. No confirmations is "n/a" (`None`), never 0 %.
"""

from typing import Final

PROFILE_RATE_MIN_RECORDED_EVENTS: Final = 3


def attendance_rate_percent(participant_records: int, confirmations: int | None) -> int | None:
    if confirmations is None or confirmations <= 0:
        return None
    return (200 * participant_records + confirmations) // (2 * confirmations)


def profile_attendance_rate_percent(
    recorded_events_held: int, participant_records: int, confirmations: int
) -> int | None:
    """Shown only from 3 recorded events held (BRQ-02 R3); otherwise "—" (`None`)."""
    if recorded_events_held < PROFILE_RATE_MIN_RECORDED_EVENTS:
        return None
    return attendance_rate_percent(participant_records, confirmations)
