import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.common.localization.service import SUPPORTED_LOCALES
from app.modules.notifications.application.texts.notification_message_text import (
    NotificationTextError,
    notification_message_text,
    notification_text_keys,
)
from app.modules.notifications.application.texts.staff_alert_message_text import (
    staff_alert_text_keys,
)
from app.modules.notifications.domain.enums import NotificationType, NotificationVariant
from app.modules.notifications.domain.rules.catalog import ALLOWED_VARIANTS
from app.modules.notifications.domain.rules.params import (
    NotificationParams,
    build_notification_params,
)

T = NotificationType
V = NotificationVariant
TRANSLATIONS = Path(__file__).resolve().parents[3] / "app/common/localization/translations"
FORBIDDEN = (
    "verified",
    "safe",
    "checked",
    "проверен",
    "безопасн",
    "тексерілген",
    "қауіпсіз",
)
START = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
END = datetime(2026, 12, 5, 12, 30, tzinfo=UTC)

SAMPLE_PARAMS: dict[NotificationType, NotificationParams] = {
    T.JOIN_REQUEST_RECEIVED: {"event_title": "Hike"},
    T.JOIN_REQUEST_DECIDED: {"event_title": "Hike"},
    T.WAITLIST_PROMOTED: {"event_title": "Hike"},
    T.EVENT_CHANGED: build_notification_params(
        T.EVENT_CHANGED,
        {"event_title": "Hike", "old": {"start_at": START}, "new": {"start_at": END}},
        is_private_event=False,
    ),
    T.EVENT_CANCELLED: {"event_title": "Hike"},
    T.REMINDER_24H: build_notification_params(
        T.REMINDER_24H, {"event_title": "Hike", "start_at": START}, is_private_event=False
    ),
    T.REMINDER_2H: build_notification_params(
        T.REMINDER_2H,
        {"event_title": "Hike", "start_at": START, "place_name": "Park"},
        is_private_event=False,
    ),
    T.EVENT_REVIEW_STATUS: {"event_title": "Hike", "rule_code": "C-4"},
    T.CHAT_MESSAGE: {"event_title": "Hike", "preview": "See you at the gate"},
    T.CASE_UPDATE: {"case_number": "R-000123"},
    T.DECISION_APPLIED: build_notification_params(
        T.DECISION_APPLIED,
        {"rule_code": "C-4", "ends_at": END, "appeal_until": END},
        is_private_event=False,
    ),
    T.EVENT_INVITATION: {"event_title": "Hike"},
    T.ACCOUNT_SECURITY: {"platform": "android"},
    T.DATA_EXPORT: build_notification_params(
        T.DATA_EXPORT, {"link_expires_at": END}, is_private_event=False
    ),
    T.CHECK_OFF_REMINDER: {"event_title": "Hike"},
    T.MARKETING_RECOMMENDATION: {"event_title": "Hike"},
    T.MARKETING_NEWS: {},
    T.INCIDENT_NOTICE: {"incident_texts": {"ru": "Текст", "kk": "Мәтін", "en": "Text"}},
}

ALL_RENDERINGS = [
    (notification_type, variant, language)
    for notification_type, variants in ALLOWED_VARIANTS.items()
    for variant in sorted(variants, key=str)
    for language in sorted(SUPPORTED_LOCALES)
]


def _catalog(language: str) -> dict[str, str]:
    return json.loads((TRANSLATIONS / f"{language}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("language", sorted(SUPPORTED_LOCALES))
def test_every_notification_key_exists_in_every_language(language: str) -> None:
    catalog = _catalog(language)
    keys = notification_text_keys() | staff_alert_text_keys()

    missing = sorted(key for key in keys if not catalog.get(key, "").strip())

    assert missing == [], f"{language}: missing notification texts {missing}"


@pytest.mark.parametrize("language", sorted(SUPPORTED_LOCALES))
def test_notification_texts_avoid_the_forbidden_words(language: str) -> None:
    catalog = _catalog(language)
    for key, text in catalog.items():
        if key.startswith("notifications_"):
            assert not any(word in text.casefold() for word in FORBIDDEN), (language, key)


@pytest.mark.parametrize(("notification_type", "variant", "language"), ALL_RENDERINGS)
def test_every_type_and_variant_renders_in_every_language(
    notification_type: NotificationType, variant: NotificationVariant | None, language: str
) -> None:
    text = notification_message_text(
        notification_type, variant, SAMPLE_PARAMS[notification_type], language
    )

    for part in (text.title, text.message):
        assert part.strip()
        assert "notifications_" not in part
        assert "{" not in part and "}" not in part


def test_times_are_formatted_with_babel_in_asia_almaty() -> None:
    params = SAMPLE_PARAMS[T.REMINDER_24H]

    ru = notification_message_text(T.REMINDER_24H, None, params, "ru")
    en = notification_message_text(T.REMINDER_24H, None, params, "en")
    kk = notification_message_text(T.REMINDER_24H, None, params, "kk")

    assert ru.message == "Встреча «Hike» начнётся 5 декабря, 14:00. Вы придёте?"
    assert en.message == "“Hike” starts on 5 December, 14:00. Are you coming?"
    assert "14:00" in kk.message and "желтоқсан" in kk.message


def test_an_unsupported_or_missing_language_renders_russian() -> None:
    params = SAMPLE_PARAMS[T.EVENT_INVITATION]

    assert notification_message_text(T.EVENT_INVITATION, None, params, "de").title == (
        "Приглашение на встречу"
    )
    assert notification_message_text(T.EVENT_INVITATION, None, params, "").title == (
        "Приглашение на встречу"
    )


def test_n4_shows_old_and_new_values() -> None:
    params = build_notification_params(
        T.EVENT_CHANGED,
        {
            "event_title": "Hike",
            "old": {"start_at": START, "place_name": "Park"},
            "new": {"start_at": END, "place_name": "Lake", "end_at": END},
        },
        is_private_event=False,
    )

    text = notification_message_text(T.EVENT_CHANGED, None, params, "en")

    assert text.message == (
        "“Hike”: start 5 December, 14:00 → 5 December, 17:30; "
        "end — → 5 December, 17:30; place Park → Lake"
    )


def test_n4_of_a_private_event_with_only_location_changes_gives_the_generic_text() -> None:
    params = build_notification_params(
        T.EVENT_CHANGED,
        {"event_title": "Hike", "old": {"place_name": "Flat 1"}, "new": {"place_name": "Flat 2"}},
        is_private_event=True,
    )

    text = notification_message_text(T.EVENT_CHANGED, None, params, "en")

    assert text.message == "The details of “Hike” changed. Open the event to see them"
    assert "Flat" not in text.message


def test_n7_of_a_private_event_says_see_the_event_unless_a_member_location_is_given() -> None:
    params = build_notification_params(
        T.REMINDER_2H,
        {"event_title": "Hike", "start_at": START, "place_name": "Flat 1"},
        is_private_event=True,
    )

    push_text = notification_message_text(T.REMINDER_2H, None, params, "en")
    member_text = notification_message_text(
        T.REMINDER_2H, None, params, "en", member_location="Flat 1"
    )

    assert push_text.message == "“Hike” starts at 14:00. See the event for details"
    assert member_text.message == "“Hike” starts at 14:00. Place: Flat 1"


def test_n7_of_a_public_event_prefers_the_meeting_point() -> None:
    params = build_notification_params(
        T.REMINDER_2H,
        {"event_title": "Hike", "start_at": START, "place_name": "Park", "meeting_point": "Gate"},
        is_private_event=False,
    )

    text = notification_message_text(T.REMINDER_2H, None, params, "ru")

    assert text.message == "Встреча «Hike» начнётся в 14:00. Место: Gate"


def test_n9_message_is_the_preview_and_carries_no_author() -> None:
    params = build_notification_params(
        T.CHAT_MESSAGE, {"event_title": "Hike", "preview": "a" * 100}, is_private_event=False
    )

    text = notification_message_text(T.CHAT_MESSAGE, None, params, "kk")

    assert len(text.message) == 60
    assert text.title == "«Hike» чатында жаңа хабарлама"


def test_n11_adds_the_rule_end_and_appeal_deadline_only_when_present() -> None:
    full = notification_message_text(
        T.DECISION_APPLIED, V.APPLIED, SAMPLE_PARAMS[T.DECISION_APPLIED], "en"
    )
    bare = notification_message_text(T.DECISION_APPLIED, V.APPLIED, {}, "en")
    lifted = notification_message_text(
        T.DECISION_APPLIED, V.LIFTED, SAMPLE_PARAMS[T.DECISION_APPLIED], "en"
    )

    assert full.message == (
        "A moderation decision was applied to your account or content. Rule: C-4. "
        "In effect until 5 December, 17:30. You can appeal until 5 December, 17:30."
    )
    assert bare.message == "A moderation decision was applied to your account or content."
    assert lifted.message == "The restriction on your account was lifted"


def test_n11_reversed_is_the_same_neutral_text_without_rule_or_dates() -> None:
    text = notification_message_text(
        T.DECISION_APPLIED, V.REVERSED, SAMPLE_PARAMS[T.DECISION_APPLIED], "en"
    )

    assert (text.title, text.message) == (
        "Decision reversed",
        "A moderation decision about your content was reversed",
    )


def test_n8_declined_names_the_rule() -> None:
    text = notification_message_text(
        T.EVENT_REVIEW_STATUS, V.DECLINED, {"event_title": "Hike", "rule_code": "C-4"}, "ru"
    )

    assert text.message == "Модератор отклонил встречу «Hike». Правило: C-4."


def test_n13_new_sign_in_names_the_platform_when_known() -> None:
    with_platform = notification_message_text(
        T.ACCOUNT_SECURITY, V.NEW_SIGN_IN, {"platform": "ios"}, "en"
    )
    without = notification_message_text(T.ACCOUNT_SECURITY, V.NEW_SIGN_IN, {}, "en")

    assert "(iOS)" in with_platform.message
    assert "(" not in without.message


def test_the_incident_notice_uses_the_staff_text_in_the_language_or_russian() -> None:
    params: NotificationParams = {"incident_texts": {"ru": "Текст", "en": "Text"}}

    assert notification_message_text(T.INCIDENT_NOTICE, None, params, "en").message == "Text"
    assert notification_message_text(T.INCIDENT_NOTICE, None, params, "kk").message == "Текст"
    with pytest.raises(NotificationTextError):
        notification_message_text(T.INCIDENT_NOTICE, None, {}, "ru")


def test_user_content_with_braces_is_inserted_as_written() -> None:
    text = notification_message_text(
        T.EVENT_INVITATION, None, {"event_title": "{start_at} party"}, "en"
    )

    assert text.message == "You are invited to “{start_at} party”"


def test_a_wrong_variant_or_a_missing_param_is_a_programming_error() -> None:
    with pytest.raises(NotificationTextError):
        notification_message_text(T.CASE_UPDATE, V.APPROVED, {"case_number": "1"}, "ru")
    with pytest.raises(NotificationTextError):
        notification_message_text(T.CASE_UPDATE, V.RECEIVED, {}, "ru")
    with pytest.raises(NotificationTextError):
        notification_message_text(T.REMINDER_2H, None, {"event_title": "Hike"}, "ru")


def test_n4_shows_a_dash_for_a_field_that_had_no_value() -> None:
    params = build_notification_params(
        T.EVENT_CHANGED,
        {"event_title": "Hike", "old": {"meeting_point": None}, "new": {"meeting_point": "Gate"}},
        is_private_event=False,
    )

    text = notification_message_text(T.EVENT_CHANGED, None, params, "en")

    assert text.message == "“Hike”: meeting point — → Gate"


def test_every_n8_variant_keeps_sentences_apart_from_the_rule() -> None:
    for variant in sorted(ALLOWED_VARIANTS[T.EVENT_REVIEW_STATUS], key=str):
        for language in sorted(SUPPORTED_LOCALES):
            text = notification_message_text(
                T.EVENT_REVIEW_STATUS,
                variant,
                {"event_title": "Hike", "rule_code": "C-4"},
                language,
            )
            assert ". " in text.message, (variant, language)


def test_a_blank_chat_preview_gives_the_open_the_chat_text() -> None:
    params = build_notification_params(
        T.CHAT_MESSAGE, {"event_title": "Hike", "preview": "   "}, is_private_event=False
    )

    text = notification_message_text(T.CHAT_MESSAGE, None, params, "en")

    assert params == {"event_title": "Hike"}
    assert text.message == "Open the chat to read it"
