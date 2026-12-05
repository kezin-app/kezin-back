import pytest

from app.common.localization.service import SUPPORTED_LOCALES
from app.modules.notifications.application.texts.notification_message_text import (
    NotificationTextError,
)
from app.modules.notifications.application.texts.staff_alert_message_text import (
    staff_alert_message_text,
)
from app.modules.notifications.domain.enums import StaffAlertType

S = StaffAlertType
DUE = "2026-12-06T05:00:00+00:00"
SAMPLE_PARAMS: dict[StaffAlertType, dict[str, str]] = {
    S.CASE_DEADLINE_80: {"case_number": "R-000123", "due_at": DUE},
    S.CASE_OVERDUE: {"case_number": "R-000123"},
    S.EMERGENCY_ADMIN_ACTIVITY: {},
    S.DAILY_USERS_THRESHOLD: {"user_count": "80000"},
    S.INCIDENT_REGISTERED: {"incident_number": "I-7"},
    S.INCIDENT_DEADLINE_75: {"incident_number": "I-7", "due_at": DUE},
    S.INCIDENT_OVERDUE: {"incident_number": "I-7"},
    S.DELETION_DUE_SOON: {"due_at": DUE},
    S.STAFF_ACCOUNT_LOCKED: {"locked_until": DUE},
    S.AGE_REVIEW_QUEUED: {},
    S.AUDIT_CHAIN_MISMATCH: {},
}


@pytest.mark.parametrize("alert_type", list(StaffAlertType))
@pytest.mark.parametrize("language", sorted(SUPPORTED_LOCALES))
def test_every_staff_alert_renders_in_every_language(
    alert_type: StaffAlertType, language: str
) -> None:
    text = staff_alert_message_text(alert_type, SAMPLE_PARAMS[alert_type], language)

    for part in (text.title, text.message):
        assert part.strip()
        assert "notifications_" not in part
        assert "{" not in part
    assert len(text.title) <= 200


def test_the_deadline_is_shown_in_asia_almaty() -> None:
    text = staff_alert_message_text(S.CASE_DEADLINE_80, SAMPLE_PARAMS[S.CASE_DEADLINE_80], "en")

    assert text.message == (
        "80% of the deadline for case No. R-000123 has passed. Due: 6 December, 10:00"
    )


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        ("1", "Из Казахстана уже 1 пользователь"),
        ("3", "Из Казахстана уже 3 пользователя"),
        ("5", "Из Казахстана уже 5 пользователей"),
        ("80000", "Из Казахстана уже 80\xa0000 пользователей"),
    ],
)
def test_counts_use_babel_plurals_and_number_format(count: str, expected: str) -> None:
    text = staff_alert_message_text(S.DAILY_USERS_THRESHOLD, {"user_count": count}, "ru")

    assert text.message == expected


def test_english_plural_and_a_missing_count() -> None:
    one = staff_alert_message_text(S.DAILY_USERS_THRESHOLD, {"user_count": "1"}, "en")
    many = staff_alert_message_text(S.DAILY_USERS_THRESHOLD, {"user_count": "80000"}, "en")

    assert one.message == "There is already 1 user from Kazakhstan"
    assert many.message == "There are already 80,000 users from Kazakhstan"
    with pytest.raises(NotificationTextError):
        staff_alert_message_text(S.DAILY_USERS_THRESHOLD, {}, "en")
