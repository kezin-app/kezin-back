import json
from uuid import uuid4

from app.modules.notifications.application.mappers.push_notification_mapper import (
    to_push_notification,
)
from app.modules.notifications.domain.entities import NotificationPushPayload, NotificationTarget
from app.modules.notifications.domain.enums import (
    NotificationPushAction,
    NotificationTargetType,
    NotificationType,
)


def test_the_port_notification_carries_the_contract_fields_as_text() -> None:
    notification_id, event_id = uuid4(), uuid4()
    payload = NotificationPushPayload(
        notification_id=notification_id,
        type=NotificationType.REMINDER_24H,
        title="Tomorrow",
        body="Board games at 19:00",
        target=NotificationTarget(type=NotificationTargetType.EVENT, event_id=event_id),
        actions=(NotificationPushAction.CONFIRM_ATTENDANCE,),
        collapse_key=str(notification_id),
    )

    notification = to_push_notification(payload, "device-token")

    assert notification.device_tokens == ("device-token",)
    assert notification.title == "Tomorrow"
    assert notification.body == "Board games at 19:00"
    assert notification.collapse_key == str(notification_id)
    assert notification.notification_type == "reminder_24h"
    assert set(notification.payload) == {
        "notification_id",
        "type",
        "target",
        "actions",
        "collapse_key",
    }
    assert json.loads(notification.payload["target"]) == {
        "type": "event",
        "event_id": str(event_id),
        "chat_id": None,
        "request_id": None,
        "decision_id": None,
    }
    assert json.loads(notification.payload["actions"]) == ["confirm_attendance"]
    assert "device-token" not in "".join(notification.payload.values())
