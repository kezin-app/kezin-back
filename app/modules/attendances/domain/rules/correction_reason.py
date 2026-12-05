"""The mandatory reason of a staff correction (BRQ-13 A19, R13; BRQ-06 R5, AC8)."""

from typing import Final

REASON_MIN_LENGTH: Final = 5
REASON_MAX_LENGTH: Final = 500


def correction_reason(raw: str | None) -> str | None:
    """The reason as stored: trimmed, 5 to 500 characters. None when it is missing, blank, too
    short or too long (the caller answers ATTENDANCE_CORRECTION_REASON_REQUIRED)."""
    if raw is None:
        return None
    reason = raw.strip()
    if not REASON_MIN_LENGTH <= len(reason) <= REASON_MAX_LENGTH:
        return None
    return reason
