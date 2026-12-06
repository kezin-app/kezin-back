"""Value objects of rendered notification texts and the push payload (`notifications.yaml`),
and of per-type settings and push tokens (story 20-4)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from app.common.contracts.accounts import StaffRole
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotificationPushAction,
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
    PushPermission,
    PushPlatform,
    StaffAlertType,
)


@dataclass(frozen=True, slots=True)
class NotificationText:
    """A localized headline and body (`NotificationItem.title/message`, `AdminStaffAlert.title/body`)."""

    title: str
    message: str


@dataclass(frozen=True, slots=True)
class NotificationTarget:
    """Deep-link target (`NotificationTarget`): only the ids the target type needs are set."""

    type: NotificationTargetType
    event_id: UUID | None = None
    chat_id: UUID | None = None
    request_id: UUID | None = None
    decision_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class NotificationPushPayload:
    """The minimized push of one notification to one device (`NotificationPushPayload`; BRQ-10 R4,
    BR-140). Built only from type, variant and whitelisted params; it never holds a user id, a
    phone number, a Private Event address or a chat author name."""

    notification_id: UUID
    type: NotificationType
    title: str
    body: str
    target: NotificationTarget
    actions: tuple[NotificationPushAction, ...]
    collapse_key: str


# Device interface language stored with a push token; push texts use it (BRQ-10 R5, AC5).
DeviceLanguage = Literal["ru", "kk", "en"]


@dataclass(frozen=True, slots=True)
class SettingSwitch:
    """A switch the user changed (`notification_settings`). A type with no switch is on (R2)."""

    type: NotificationType
    enabled: bool
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class SettingRow:
    """One row of the settings screen: every service type, its state and whether it can be off."""

    type: NotificationType
    enabled: bool
    can_disable: bool


@dataclass(frozen=True, slots=True)
class SettingChange:
    type: NotificationType
    enabled: bool


@dataclass(frozen=True, slots=True)
class PushTokenRegistration:
    """What a device registers. `token` is the plaintext FCM token: it is only encrypted and
    hashed, never stored, returned or logged as is."""

    user_id: UUID
    session_id: UUID
    token: str
    platform: PushPlatform
    language: DeviceLanguage
    permission: PushPermission

    def __repr__(self) -> str:
        return (
            f"PushTokenRegistration(user_id={self.user_id}, session_id={self.session_id}, "
            f"platform={self.platform}, language={self.language}, permission={self.permission})"
        )


@dataclass(frozen=True, slots=True)
class StoredPushToken:
    """A stored device token without its value (`notification_push_tokens`)."""

    id: UUID
    user_id: UUID
    session_id: UUID
    platform: PushPlatform
    language: DeviceLanguage
    permission: PushPermission
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class NewNotification:
    """A center item to insert (`notifications`; story 20-5 creation pipeline)."""

    id: UUID
    user_id: UUID
    type: NotificationType
    variant: NotificationVariant | None
    params: dict[str, str | dict[str, str]]
    event_id: UUID | None
    event_title: str | None
    target: NotificationTarget
    source_outbox_id: UUID
    merge_key: str | None
    merge_window_ends_at: datetime | None
    counts_in_badge: bool
    delivery_status: DeliveryStatus
    held_until: datetime | None
    created_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class MergeCandidate:
    """An N4 row whose 10-minute merge window is still open (BRQ-10 A3)."""

    id: UUID
    params: dict[str, str | dict[str, str]]


@dataclass(frozen=True, slots=True)
class NotificationRecord:
    """What the dispatcher re-reads of one notification."""

    id: UUID
    user_id: UUID
    type: NotificationType
    variant: NotificationVariant | None
    params: dict[str, str | dict[str, str]]
    event_id: UUID | None
    target: NotificationTarget
    delivery_status: DeliveryStatus
    held_until: datetime | None
    read_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class DeviceToken:
    """A stored device token with its ciphertext, for delivery only; never logged."""

    id: UUID
    token_ciphertext: bytes
    language: DeviceLanguage
    permission: PushPermission
    # The auth session the token is bound to (story 20-7: N13 skips the session it is about).
    session_id: UUID

    def __repr__(self) -> str:
        return f"DeviceToken(id={self.id}, language={self.language}, permission={self.permission})"


@dataclass(frozen=True, slots=True)
class DueDelivery:
    """A failed delivery whose retry is due, with its device and notification."""

    id: UUID
    attempt_count: int
    first_try_at: datetime
    device: DeviceToken
    notification: NotificationRecord


@dataclass(frozen=True, slots=True)
class CenterItem:
    """One live item of the notification center as stored (story 20-3): texts are rendered at
    read time from `type`, `variant` and `params` (`notifications.md` §2)."""

    id: UUID
    type: NotificationType
    variant: NotificationVariant | None
    params: dict[str, str | dict[str, str]]
    event_id: UUID | None
    event_title: str | None
    target: NotificationTarget
    created_at: datetime
    is_read: bool
    counts_in_badge: bool


@dataclass(frozen=True, slots=True)
class NewStaffAlert:
    """A staff alert row to insert (`notification_staff_alerts`; story 20-12). `params` hold ids,
    counts and times only (BRQ-13 R7, R14). `recipient_user_id` None = every staff account with
    one of `roles`."""

    id: UUID
    alert_type: StaffAlertType
    roles: tuple[StaffRole, ...]
    recipient_user_id: UUID | None
    object_type: str | None
    object_id: UUID | None
    params: dict[str, str]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class StaffAlertRecord:
    """What the e-mail job (story 20-12) and the web-push job (story 20-14) re-read of one staff
    alert."""

    id: UUID
    alert_type: StaffAlertType
    roles: tuple[StaffRole, ...]
    recipient_user_id: UUID | None
    params: dict[str, str]
    email_sent_at: datetime | None
    # Story 20-14: the linked object the web push carries (BRQ-13 R7).
    object_type: str | None = None
    object_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class StaffAlertInboxItem:
    """One staff alert as the signed-in staff member sees it (story 20-13; `AdminStaffAlert`):
    ids, counts and times only, `read_at` from that member's own read row."""

    id: UUID
    alert_type: StaffAlertType
    object_type: str | None
    object_id: UUID | None
    params: dict[str, str]
    created_at: datetime
    read_at: datetime | None


@dataclass(frozen=True, slots=True)
class StoredStaffPushToken:
    """A stored staff web-push token without its value (`notification_staff_push_tokens`,
    Decision D-35; story 20-14)."""

    id: UUID
    user_id: UUID
    session_id: UUID
    language: DeviceLanguage
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class StaffBrowserToken:
    """A stored staff web-push token with its ciphertext, for the web push only; never logged."""

    id: UUID
    user_id: UUID
    token_ciphertext: bytes
    language: DeviceLanguage

    def __repr__(self) -> str:
        return f"StaffBrowserToken(id={self.id}, user_id={self.user_id}, language={self.language})"


@dataclass(frozen=True, slots=True)
class DueCheckOff:
    """A `scheduled` N15 schedule whose `fire_at` has passed, locked for the fire-time check
    (story 20-11)."""

    event_id: UUID
    organizer_id: UUID
    fire_at: datetime
