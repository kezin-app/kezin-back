from datetime import UTC, datetime
from uuid import UUID

from app.modules.notifications.application.mappers.push_payload_mapper import to_push_payload
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import (
    NotificationPushAction,
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
)
from app.modules.notifications.domain.rules.params import build_notification_params

T = NotificationType
NOTIFICATION_ID = UUID("00000000-0000-4000-8000-0000000000aa")
EVENT_ID = UUID("00000000-0000-4000-8000-0000000000bb")
EVENT_TARGET = NotificationTarget(type=NotificationTargetType.EVENT, event_id=EVENT_ID)
START = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


def test_n6_payload_carries_confirm_attendance_and_the_collapse_key() -> None:
    params = build_notification_params(
        T.REMINDER_24H, {"event_title": "Hike", "start_at": START}, is_private_event=False
    )

    payload = to_push_payload(NOTIFICATION_ID, T.REMINDER_24H, None, params, EVENT_TARGET, "en")

    assert payload.title == "Event tomorrow"
    assert payload.body == "“Hike” starts on 5 December, 14:00. Are you coming?"
    assert payload.actions == (NotificationPushAction.CONFIRM_ATTENDANCE,)
    assert payload.collapse_key == str(NOTIFICATION_ID)
    assert payload.target == EVENT_TARGET


def test_marketing_payload_carries_turn_off_marketing() -> None:
    payload = to_push_payload(
        NOTIFICATION_ID,
        T.MARKETING_RECOMMENDATION,
        None,
        {"event_title": "Hike"},
        EVENT_TARGET,
        "kk",
    )

    assert payload.actions == (NotificationPushAction.TURN_OFF_MARKETING,)


def test_private_n7_payload_never_holds_the_address() -> None:
    params = build_notification_params(
        T.REMINDER_2H,
        {"event_title": "Hike", "start_at": START, "place_name": "Flat 12, Abay 1"},
        is_private_event=True,
    )

    payload = to_push_payload(NOTIFICATION_ID, T.REMINDER_2H, None, params, EVENT_TARGET, "ru")

    assert "Flat" not in payload.title + payload.body
    assert payload.body == "Встреча «Hike» начнётся в 14:00. Подробности на странице встречи"


def test_n9_body_is_at_most_60_characters() -> None:
    params = build_notification_params(
        T.CHAT_MESSAGE, {"event_title": "Hike", "preview": "z" * 500}, is_private_event=False
    )
    chat_target = NotificationTarget(type=NotificationTargetType.CHAT, event_id=EVENT_ID)

    payload = to_push_payload(NOTIFICATION_ID, T.CHAT_MESSAGE, None, params, chat_target, "en")

    assert len(payload.body) == 60
    assert payload.actions == ()


def test_title_and_body_fit_the_payload_limits() -> None:
    params = build_notification_params(
        T.INCIDENT_NOTICE,
        {"incident_texts": {"ru": "очень длинный текст " * 30}},
        is_private_event=False,
    )
    target = NotificationTarget(type=NotificationTargetType.NONE)

    payload = to_push_payload(NOTIFICATION_ID, T.INCIDENT_NOTICE, None, params, target, "ru")

    assert len(payload.title) <= 120
    assert len(payload.body) == 240
    assert payload.body.endswith("…")


def test_n4_merge_reuses_the_notification_id_as_collapse_key() -> None:
    params = build_notification_params(
        T.EVENT_CHANGED, {"event_title": "Hike", "new": {"start_at": START}}, is_private_event=False
    )

    payload = to_push_payload(NOTIFICATION_ID, T.EVENT_CHANGED, None, params, EVENT_TARGET, "en")
    variant_payload = to_push_payload(
        NOTIFICATION_ID,
        T.JOIN_REQUEST_DECIDED,
        NotificationVariant.APPROVED,
        {"event_title": "Hike"},
        NotificationTarget(type=NotificationTargetType.REQUEST, request_id=EVENT_ID),
        "en",
    )

    assert payload.collapse_key == variant_payload.collapse_key == str(NOTIFICATION_ID)
