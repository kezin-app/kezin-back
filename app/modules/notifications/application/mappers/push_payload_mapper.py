"""The push payload of one notification for one device (`NotificationPushPayload`; BRQ-10 S1,
R4, R5, 4.9; BR-140).

It is built only from the stored type, variant and whitelisted params, in the device language. A
Private Event address never reaches it: the whitelist builder drops location texts of a private
event and this mapper never takes the member-only address the center may show.
"""

from collections.abc import Mapping
from typing import Final
from uuid import UUID

from app.modules.notifications.application.texts.notification_message_text import (
    notification_message_text,
)
from app.modules.notifications.domain.entities import NotificationPushPayload, NotificationTarget
from app.modules.notifications.domain.enums import NotificationType, NotificationVariant
from app.modules.notifications.domain.rules.catalog import push_actions
from app.modules.notifications.domain.rules.params import ParamValue

PUSH_TITLE_MAX_LENGTH: Final = 120
PUSH_BODY_MAX_LENGTH: Final = 240


def to_push_payload(
    notification_id: UUID,
    notification_type: NotificationType,
    variant: NotificationVariant | None,
    params: Mapping[str, ParamValue],
    target: NotificationTarget,
    language: str,
) -> NotificationPushPayload:
    """`collapse_key` is the notification id, so a merged N4 re-push replaces the earlier banner
    (BRQ-10 A3)."""
    text = notification_message_text(notification_type, variant, params, language)
    return NotificationPushPayload(
        notification_id=notification_id,
        type=notification_type,
        title=_shorten(text.title, PUSH_TITLE_MAX_LENGTH),
        body=_shorten(text.message, PUSH_BODY_MAX_LENGTH),
        target=target,
        actions=push_actions(notification_type),
        collapse_key=str(notification_id),
    )


def _shorten(text: str, max_length: int) -> str:
    if len(text) <= max_length:
        return text
    return text[: max_length - 1].rstrip() + "…"
