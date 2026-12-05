"""Which types a user may switch off, and which carry which badge rule (BRQ-10 R1, R6)."""

from typing import Final

from app.modules.notifications.domain.enums import NotificationType

T = NotificationType

# N1-N15 in order: the subjects of per-type settings (`NotificationServiceType`).
SERVICE_TYPES: Final = (
    T.JOIN_REQUEST_RECEIVED,
    T.JOIN_REQUEST_DECIDED,
    T.WAITLIST_PROMOTED,
    T.EVENT_CHANGED,
    T.EVENT_CANCELLED,
    T.REMINDER_24H,
    T.REMINDER_2H,
    T.EVENT_REVIEW_STATUS,
    T.CHAT_MESSAGE,
    T.CASE_UPDATE,
    T.DECISION_APPLIED,
    T.EVENT_INVITATION,
    T.ACCOUNT_SECURITY,
    T.DATA_EXPORT,
    T.CHECK_OFF_REMINDER,
)

# N1, N2, N6, N7, N9, N12, N15 (`notification_settings` CHECK).
OPTIONAL_TYPES: Final = frozenset(
    {
        T.JOIN_REQUEST_RECEIVED,
        T.JOIN_REQUEST_DECIDED,
        T.REMINDER_24H,
        T.REMINDER_2H,
        T.CHAT_MESSAGE,
        T.EVENT_INVITATION,
        T.CHECK_OFF_REMINDER,
    }
)

# N3, N4, N5, N8, N10, N11, N13, N14: always on.
LOCKED_TYPES: Final = frozenset(SERVICE_TYPES) - OPTIONAL_TYPES

# Held 23:00-08:00 Asia/Almaty (push only; the center item exists at once, D-20).
QUIET_HOUR_TYPES: Final = frozenset(
    {
        T.JOIN_REQUEST_RECEIVED,
        T.CHAT_MESSAGE,
        T.EVENT_INVITATION,
        T.CHECK_OFF_REMINDER,
        T.MARKETING_RECOMMENDATION,
        T.MARKETING_NEWS,
    }
)

MARKETING_TYPES: Final = frozenset({T.MARKETING_RECOMMENDATION, T.MARKETING_NEWS})


def counts_in_badge(notification_type: NotificationType) -> bool:
    """N9 chat items are counted on My events, not in the Notifications badge (R6, AC17)."""
    return notification_type is not T.CHAT_MESSAGE
