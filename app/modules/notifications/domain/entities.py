"""Value objects of rendered notification texts and the push payload (`notifications.yaml`)."""

from dataclasses import dataclass
from uuid import UUID

from app.modules.notifications.domain.enums import (
    NotificationPushAction,
    NotificationTargetType,
    NotificationType,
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
