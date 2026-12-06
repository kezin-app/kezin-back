from datetime import UTC, date, datetime

from app.modules.notifications.domain.rules.marketing import (
    MARKETING_CAP,
    SEND_MARKETING_RECOMMENDATIONS_CRON,
    marketing_source_id,
    page_queueing_lock,
    week_start,
    within_cap,
)
from app.modules.notifications.domain.rules.quiet_hours import ALMATY


def test_the_cron_fires_on_monday_at_eleven_in_almaty() -> None:
    minute, hour, day_of_month, month, day_of_week = SEND_MARKETING_RECOMMENDATIONS_CRON.split()
    assert (day_of_month, month, day_of_week) == ("*", "*", "1")
    tick = datetime(2026, 12, 7, int(hour), int(minute), tzinfo=UTC)  # a Monday
    local = tick.astimezone(ALMATY)
    assert (local.weekday(), local.hour, local.minute) == (0, 11, 0)


def test_the_week_is_the_almaty_monday() -> None:
    # Sunday 23:30 UTC is already Monday 04:30 in Almaty.
    assert week_start(datetime(2026, 12, 6, 23, 30, tzinfo=UTC)) == date(2026, 12, 7)
    assert week_start(datetime(2026, 12, 9, 10, 0, tzinfo=UTC)) == date(2026, 12, 7)
    assert week_start(datetime(2026, 12, 7, 6, 0, tzinfo=UTC)) == date(2026, 12, 7)


def test_the_source_id_follows_the_week_only() -> None:
    assert marketing_source_id(date(2026, 12, 7)) == marketing_source_id(date(2026, 12, 7))
    assert marketing_source_id(date(2026, 12, 7)) != marketing_source_id(date(2026, 12, 14))
    assert page_queueing_lock(date(2026, 12, 7), 100).endswith(":2026-12-07:100")


def test_the_cap_allows_fewer_than_two_in_the_window() -> None:
    assert [within_cap(count) for count in range(MARKETING_CAP + 1)] == [True, True, False]
