"""The vendor port's `PushNotification` for one device, from a `NotificationPushPayload`
(BRQ-10 R4; Decision D-E20-3: one call per device). Push data values are strings, so `target`
and `actions` travel as compact JSON with the field names of the contract schema."""

import json

from app.common.integrations.push import PushNotification
from app.modules.notifications.domain.entities import NotificationPushPayload


def to_push_notification(payload: NotificationPushPayload, device_token: str) -> PushNotification:
    target = payload.target
    return PushNotification(
        device_tokens=(device_token,),
        notification_type=payload.type.value,
        payload={
            "notification_id": str(payload.notification_id),
            "type": payload.type.value,
            "target": _json(
                {
                    "type": target.type.value,
                    "event_id": _id(target.event_id),
                    "chat_id": _id(target.chat_id),
                    "request_id": _id(target.request_id),
                    "decision_id": _id(target.decision_id),
                }
            ),
            "actions": _json([action.value for action in payload.actions]),
            "collapse_key": payload.collapse_key,
        },
        title=payload.title,
        body=payload.body,
        collapse_key=payload.collapse_key,
    )


def _id(value: object) -> str | None:
    return None if value is None else str(value)


def _json(value: object) -> str:
    return json.dumps(value, separators=(",", ":"))
