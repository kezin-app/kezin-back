from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.modules.notifications.domain.enums import NotificationType, StaffAlertType
from app.modules.notifications.domain.rules.params import (
    ALLOWED_PARAMS,
    ALLOWED_STAFF_PARAMS,
    ParamNotAllowedError,
    build_notification_params,
    build_staff_alert_params,
    cut_chat_preview,
)

T = NotificationType
START = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


def test_every_type_and_staff_alert_type_has_a_whitelist() -> None:
    assert set(ALLOWED_PARAMS) == set(NotificationType)
    assert set(ALLOWED_STAFF_PARAMS) == set(StaffAlertType)


@pytest.mark.parametrize("key", ["phone", "phone_number", "address", "author_name", "user_id"])
def test_a_key_outside_the_whitelist_is_rejected(key: str) -> None:
    with pytest.raises(ParamNotAllowedError):
        build_notification_params(
            T.CHAT_MESSAGE, {"event_title": "Hike", key: "x"}, is_private_event=False
        )


def test_a_key_of_another_type_is_rejected() -> None:
    with pytest.raises(ParamNotAllowedError):
        build_notification_params(
            T.JOIN_REQUEST_RECEIVED, {"preview": "hello"}, is_private_event=False
        )


def test_times_are_stored_as_utc_iso_text_and_naive_times_are_rejected() -> None:
    almaty_time = START.astimezone(timezone(timedelta(hours=5)))

    params = build_notification_params(
        T.REMINDER_24H, {"start_at": almaty_time}, is_private_event=False
    )

    assert params == {"start_at": "2026-12-05T09:00:00+00:00"}
    with pytest.raises(ParamNotAllowedError):
        build_notification_params(
            T.REMINDER_24H, {"start_at": datetime(2026, 12, 5, 9)}, is_private_event=False
        )


def test_none_values_are_left_out() -> None:
    assert (
        build_notification_params(T.DECISION_APPLIED, {"rule_code": None}, is_private_event=False)
        == {}
    )


def test_location_texts_of_a_private_event_never_reach_the_params() -> None:
    raw = {
        "event_title": "Board games",
        "start_at": START,
        "place_name": "Flat 12, Abay 1",
        "meeting_point": "Second entrance",
    }

    private = build_notification_params(T.REMINDER_2H, raw, is_private_event=True)
    public = build_notification_params(T.REMINDER_2H, raw, is_private_event=False)

    assert set(private) == {"event_title", "start_at"}
    assert public["place_name"] == "Flat 12, Abay 1"


def test_event_change_values_are_whitelisted_and_private_locations_dropped() -> None:
    raw = {
        "event_title": "Board games",
        "old": {"start_at": START, "place_name": "Old flat"},
        "new": {"start_at": START + timedelta(hours=1), "place_name": "New flat"},
    }

    params = build_notification_params(T.EVENT_CHANGED, raw, is_private_event=True)

    assert params["old"] == {"start_at": "2026-12-05T09:00:00+00:00"}
    assert params["new"] == {"start_at": "2026-12-05T10:00:00+00:00"}
    with pytest.raises(ParamNotAllowedError):
        build_notification_params(T.EVENT_CHANGED, {"new": {"phone": "x"}}, is_private_event=False)


def test_the_chat_preview_is_cut_to_60_characters() -> None:
    long_text = "word " * 30

    params = build_notification_params(
        T.CHAT_MESSAGE, {"preview": long_text}, is_private_event=False
    )

    assert len(params["preview"]) == 60
    assert params["preview"].endswith("…")
    assert cut_chat_preview("  short\n text ") == "short text"
    assert cut_chat_preview("x" * 60) == "x" * 60


def test_the_event_title_is_cut_to_the_snapshot_length() -> None:
    params = build_notification_params(
        T.EVENT_INVITATION, {"event_title": "e" * 100}, is_private_event=False
    )

    assert params["event_title"] == "e" * 80


def test_the_platform_is_one_of_the_known_values() -> None:
    assert build_notification_params(
        T.ACCOUNT_SECURITY, {"platform": "ios"}, is_private_event=False
    ) == {"platform": "ios"}
    with pytest.raises(ParamNotAllowedError):
        build_notification_params(
            T.ACCOUNT_SECURITY, {"platform": "Pixel of Aidar"}, is_private_event=False
        )


def test_incident_texts_keep_supported_languages_only() -> None:
    params = build_notification_params(
        T.INCIDENT_NOTICE,
        {"incident_texts": {"ru": " Текст ", "en": "Text", "kk": " "}},
        is_private_event=False,
    )

    assert params == {"incident_texts": {"ru": "Текст", "en": "Text"}}
    with pytest.raises(ParamNotAllowedError):
        build_notification_params(
            T.INCIDENT_NOTICE, {"incident_texts": {"de": "Text"}}, is_private_event=False
        )
    with pytest.raises(ParamNotAllowedError):
        build_notification_params(
            T.INCIDENT_NOTICE, {"incident_texts": {"ru": " "}}, is_private_event=False
        )


def test_staff_alert_params_are_ids_counts_and_times_only() -> None:
    params = build_staff_alert_params(
        StaffAlertType.CASE_DEADLINE_80,
        {"case_number": "R-000123", "due_at": "2026-12-06T10:00:00+05:00"},
    )

    assert params == {"case_number": "R-000123", "due_at": "2026-12-06T05:00:00+00:00"}
    assert build_staff_alert_params(
        StaffAlertType.DAILY_USERS_THRESHOLD, {"user_count": "80000"}
    ) == {"user_count": "80000"}
    with pytest.raises(ParamNotAllowedError):
        build_staff_alert_params(StaffAlertType.CASE_OVERDUE, {"phone": "x"})
    with pytest.raises(ParamNotAllowedError):
        build_staff_alert_params(StaffAlertType.DAILY_USERS_THRESHOLD, {"user_count": -1})
    with pytest.raises(ParamNotAllowedError):
        build_staff_alert_params(StaffAlertType.DELETION_DUE_SOON, {"due_at": "tomorrow"})
