"""Which types a user may switch off, and which carry which badge rule (BRQ-10 R1, R6)."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from app.modules.notifications.domain.enums import (
    NotificationPushAction,
    NotificationType,
    NotificationVariant,
)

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


V = NotificationVariant

# The variants each type accepts (`notifications.md` §2); `None` is a type without variants.
ALLOWED_VARIANTS: Final[Mapping[NotificationType, frozenset[NotificationVariant | None]]] = (
    MappingProxyType(
        {
            T.JOIN_REQUEST_RECEIVED: frozenset({None}),
            T.JOIN_REQUEST_DECIDED: frozenset({V.APPROVED, V.DECLINED}),
            T.WAITLIST_PROMOTED: frozenset({None}),
            T.EVENT_CHANGED: frozenset({None}),
            T.EVENT_CANCELLED: frozenset(
                {
                    V.CANCELLED,
                    V.UNPUBLISHED,
                    V.NO_LONGER_AVAILABLE,
                    V.SEAT_RELEASED,
                    V.NO_SEAT_AT_START,
                }
            ),
            T.REMINDER_24H: frozenset({None}),
            T.REMINDER_2H: frozenset({None}),
            T.EVENT_REVIEW_STATUS: frozenset(
                {
                    V.UNDER_REVIEW,
                    V.PUBLISHED,
                    V.DECLINED,
                    V.PLACE_HOURS_CHANGED,
                    V.PHOTO_REMOVED,
                }
            ),
            T.CHAT_MESSAGE: frozenset({None}),
            T.CASE_UPDATE: frozenset({V.RECEIVED, V.STATUS_CHANGED, V.ANSWERED}),
            T.DECISION_APPLIED: frozenset({V.APPLIED, V.LIFTED, V.REVERSED}),
            T.EVENT_INVITATION: frozenset({None}),
            T.ACCOUNT_SECURITY: frozenset(
                {V.NEW_SIGN_IN, V.SIGNED_OUT_ELSEWHERE, V.DELETION_CONFIRMED}
            ),
            T.DATA_EXPORT: frozenset({V.READY, V.EXPIRED}),
            T.CHECK_OFF_REMINDER: frozenset({None}),
            T.MARKETING_RECOMMENDATION: frozenset({None}),
            T.MARKETING_NEWS: frozenset({None}),
            T.INCIDENT_NOTICE: frozenset({None}),
        }
    )
)


def push_actions(notification_type: NotificationType) -> tuple[NotificationPushAction, ...]:
    """`confirm_attendance` on N6 (AC3); `turn_off_marketing` on every marketing push (S2)."""
    if notification_type is T.REMINDER_24H:
        return (NotificationPushAction.CONFIRM_ATTENDANCE,)
    if notification_type in MARKETING_TYPES:
        return (NotificationPushAction.TURN_OFF_MARKETING,)
    return ()


# N11 tells a user about a measure, and a suspension or a ban is the measure: users may already
# have derived the new status when the item is created (D-NTF-10-3).
RESTRICTED_STATUSES: Final = frozenset({"suspended", "banned"})


def accepts_recipient_status(
    notification_type: NotificationType, variant: NotificationVariant | None, status: str
) -> bool:
    """Only `active` accounts get notification rows (`notifications.md` §2), except N13
    "deletion confirmed": the deletion request that triggers it has already made the account
    `deletion_requested` (BRQ-10 4.2; D-NTF-7-1), and N11, which also reaches a suspended or
    banned account (D-NTF-10-3). The push stays for `active` accounts only: the same request
    revokes every session and so removes every device token (BRQ-10 4.7)."""
    if status == "active":
        return True
    if notification_type is T.DECISION_APPLIED:
        return status in RESTRICTED_STATUSES
    return (
        status == "deletion_requested"
        and notification_type is T.ACCOUNT_SECURITY
        and variant is V.DELETION_CONFIRMED
    )


def is_allowed_variant(
    notification_type: NotificationType, variant: NotificationVariant | None
) -> bool:
    return variant in ALLOWED_VARIANTS[notification_type]
