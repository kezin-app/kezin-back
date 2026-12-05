from datetime import UTC, datetime

import pytest

from app.modules.notifications.domain.enums import NotificationType as T
from app.modules.notifications.domain.rules.quiet_hours import ALMATY, held_until


def _almaty(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=ALMATY)


@pytest.mark.parametrize(
    ("local", "expected"),
    [
        (_almaty(5, 23, 0), _almaty(6, 8)),
        (_almaty(5, 23, 30), _almaty(6, 8)),
        (_almaty(6, 0, 0), _almaty(6, 8)),
        (_almaty(6, 7, 59), _almaty(6, 8)),
    ],
)
def test_held_types_wait_for_the_next_eight_oclock_in_almaty(
    local: datetime, expected: datetime
) -> None:
    released = held_until(T.JOIN_REQUEST_RECEIVED, local.astimezone(UTC))

    assert released == expected
    assert released is not None and released.utcoffset() == expected.utcoffset()


@pytest.mark.parametrize("local", [_almaty(6, 8, 0), _almaty(6, 12, 0), _almaty(6, 22, 59)])
def test_held_types_go_out_at_once_by_day(local: datetime) -> None:
    assert held_until(T.CHAT_MESSAGE, local.astimezone(UTC)) is None


@pytest.mark.parametrize(
    "notification_type",
    [
        T.JOIN_REQUEST_RECEIVED,
        T.CHAT_MESSAGE,
        T.EVENT_INVITATION,
        T.CHECK_OFF_REMINDER,
        T.MARKETING_RECOMMENDATION,
        T.MARKETING_NEWS,
    ],
)
def test_n1_n9_n12_n15_and_marketing_are_held_at_night(notification_type: T) -> None:
    assert held_until(notification_type, _almaty(6, 2).astimezone(UTC)) == _almaty(6, 8)


@pytest.mark.parametrize(
    "notification_type",
    [
        T.WAITLIST_PROMOTED,
        T.EVENT_CHANGED,
        T.EVENT_CANCELLED,
        T.REMINDER_2H,
        T.JOIN_REQUEST_DECIDED,
        T.REMINDER_24H,
        T.EVENT_REVIEW_STATUS,
        T.CASE_UPDATE,
        T.DECISION_APPLIED,
        T.ACCOUNT_SECURITY,
        T.DATA_EXPORT,
        T.INCIDENT_NOTICE,
    ],
)
def test_other_types_are_never_held(notification_type: T) -> None:
    assert held_until(notification_type, _almaty(6, 2).astimezone(UTC)) is None


def test_the_boundary_uses_the_almaty_zone_not_utc() -> None:
    assert held_until(T.CHAT_MESSAGE, datetime(2026, 12, 5, 18, 0, tzinfo=UTC)) == _almaty(6, 8)
    assert held_until(T.CHAT_MESSAGE, datetime(2026, 12, 5, 17, 59, tzinfo=UTC)) is None
    assert held_until(T.CHAT_MESSAGE, datetime(2026, 12, 6, 3, 0, tzinfo=UTC)) is None
