"""Notification vocabularies (`notifications.md` §2; `notifications.yaml` components)."""

from enum import StrEnum


class NotificationType(StrEnum):
    """N1-N15 (BRQ-10 R1), the marketing types (R3) and the incident notice (Q-NOTIFICATIONS-2)."""

    JOIN_REQUEST_RECEIVED = "join_request_received"  # N1
    JOIN_REQUEST_DECIDED = "join_request_decided"  # N2
    WAITLIST_PROMOTED = "waitlist_promoted"  # N3
    EVENT_CHANGED = "event_changed"  # N4
    EVENT_CANCELLED = "event_cancelled"  # N5
    REMINDER_24H = "reminder_24h"  # N6
    REMINDER_2H = "reminder_2h"  # N7
    EVENT_REVIEW_STATUS = "event_review_status"  # N8
    CHAT_MESSAGE = "chat_message"  # N9
    CASE_UPDATE = "case_update"  # N10
    DECISION_APPLIED = "decision_applied"  # N11
    EVENT_INVITATION = "event_invitation"  # N12
    ACCOUNT_SECURITY = "account_security"  # N13
    DATA_EXPORT = "data_export"  # N14
    CHECK_OFF_REMINDER = "check_off_reminder"  # N15
    MARKETING_RECOMMENDATION = "marketing_recommendation"
    MARKETING_NEWS = "marketing_news"  # reserved: nothing creates it (Q-NOTIFICATIONS-4)
    INCIDENT_NOTICE = "incident_notice"


class NotificationVariant(StrEnum):
    """The subtype that picks the text (`notifications.variant`)."""

    APPROVED = "approved"  # N2
    DECLINED = "declined"  # N2, N8
    CANCELLED = "cancelled"  # N5
    UNPUBLISHED = "unpublished"  # N5
    NO_LONGER_AVAILABLE = "no_longer_available"  # N5
    SEAT_RELEASED = "seat_released"  # N5 (Q-PARTICIPATIONS-10)
    NO_SEAT_AT_START = "no_seat_at_start"  # N5 (Q-PARTICIPATIONS-10)
    UNDER_REVIEW = "under_review"  # N8
    PUBLISHED = "published"  # N8
    PLACE_HOURS_CHANGED = "place_hours_changed"  # N8 (D-20: no own N-type)
    PHOTO_REMOVED = "photo_removed"  # N8 (D-20: no own N-type)
    RECEIVED = "received"  # N10
    STATUS_CHANGED = "status_changed"  # N10
    ANSWERED = "answered"  # N10
    APPLIED = "applied"  # N11
    LIFTED = "lifted"  # N11
    REVERSED = "reversed"  # N11, a restored content measure
    NEW_SIGN_IN = "new_sign_in"  # N13
    SIGNED_OUT_ELSEWHERE = "signed_out_elsewhere"  # N13
    DELETION_CONFIRMED = "deletion_confirmed"  # N13
    READY = "ready"  # N14
    EXPIRED = "expired"  # N14


class NotificationTargetType(StrEnum):
    EVENT = "event"
    EVENT_REQUESTS = "event_requests"
    CHAT = "chat"
    REQUEST = "request"
    DECISION = "decision"
    ATTENDANCE_CHECK_OFF = "attendance_check_off"
    SETTINGS = "settings"
    NOTIFICATION_SETTINGS = "notification_settings"
    NONE = "none"


class DeliveryStatus(StrEnum):
    """`notifications.delivery_status` (BRQ-10 4.6)."""

    PENDING = "pending"
    HELD = "held"
    SENDING = "sending"
    DELIVERED = "delivered"
    NOT_DELIVERED = "not_delivered"
    DROPPED = "dropped"


class NotDeliveredReason(StrEnum):
    NO_TOKEN = "no_token"
    PERMISSION_OFF = "permission_off"
    RETRIES_EXHAUSTED = "retries_exhausted"
    INVALID_TOKEN = "invalid_token"


class AttemptStatus(StrEnum):
    """`notification_deliveries.status` (BRQ-10 A5)."""

    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    ABANDONED = "abandoned"


class PushPlatform(StrEnum):
    IOS = "ios"
    ANDROID = "android"


class PushPermission(StrEnum):
    GRANTED = "granted"
    DENIED = "denied"
    PROVISIONAL = "provisional"


class CheckOffStatus(StrEnum):
    """`notification_check_off_schedules.status` (BRQ-10 A11)."""

    SCHEDULED = "scheduled"
    SENT = "sent"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class NotificationPushAction(StrEnum):
    """Inline push actions (`NotificationPushAction`; BRQ-10 AC3, S2 step 3)."""

    CONFIRM_ATTENDANCE = "confirm_attendance"
    TURN_OFF_MARKETING = "turn_off_marketing"


class StaffAlertType(StrEnum):
    """`AdminStaffAlertType` (`notifications.admin.yaml`; Decision D-A3)."""

    CASE_DEADLINE_80 = "case_deadline_80"
    CASE_OVERDUE = "case_overdue"
    EMERGENCY_ADMIN_ACTIVITY = "emergency_admin_activity"
    DAILY_USERS_THRESHOLD = "daily_users_threshold"
    INCIDENT_REGISTERED = "incident_registered"
    INCIDENT_DEADLINE_75 = "incident_deadline_75"
    INCIDENT_OVERDUE = "incident_overdue"
    DELETION_DUE_SOON = "deletion_due_soon"
    STAFF_ACCOUNT_LOCKED = "staff_account_locked"
    AGE_REVIEW_QUEUED = "age_review_queued"
    AUDIT_CHAIN_MISMATCH = "audit_chain_mismatch"
