from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.modules.events.domain.enums import TimeGroup
from app.modules.events.domain.rules.time_groups import time_group

ALMATY = ZoneInfo("Asia/Almaty")
# Wednesday 2026-12-02 12:00 in Almaty (UTC+5).
NOW = datetime(2026, 12, 2, 7, 0, tzinfo=UTC)


def _almaty(day: int, hour: int = 12) -> datetime:
    return datetime(2026, 12, day, hour, 0, tzinfo=ALMATY)


@pytest.mark.parametrize(
    ("start_at", "group"),
    [
        (NOW - timedelta(minutes=10), TimeGroup.TODAY),
        (_almaty(2, 23), TimeGroup.TODAY),
        (_almaty(3, 0), TimeGroup.TOMORROW),
        (_almaty(4), TimeGroup.LATER),
        (_almaty(5), TimeGroup.THIS_WEEKEND),
        (_almaty(6), TimeGroup.THIS_WEEKEND),
        (_almaty(7), TimeGroup.LATER),
        (_almaty(12), TimeGroup.LATER),
    ],
)
def test_an_event_is_grouped_by_its_almaty_date(start_at: datetime, group: TimeGroup) -> None:
    assert time_group(start_at, NOW) is group


def test_the_group_follows_the_almaty_date_not_the_utc_date() -> None:
    # 20:00 UTC on Dec 2 is 01:00 on Dec 3 in Almaty.
    assert time_group(datetime(2026, 12, 2, 20, 0, tzinfo=UTC), NOW) is TimeGroup.TOMORROW


def test_on_a_saturday_only_the_sunday_after_it_is_tomorrow_and_the_rest_is_later() -> None:
    saturday = datetime(2026, 12, 5, 7, 0, tzinfo=UTC)

    assert time_group(_almaty(5, 18), saturday) is TimeGroup.TODAY
    assert time_group(_almaty(6), saturday) is TimeGroup.TOMORROW
    assert time_group(_almaty(12), saturday) is TimeGroup.LATER


def test_on_a_sunday_the_weekend_is_today_and_next_saturday_is_later() -> None:
    sunday = datetime(2026, 12, 6, 7, 0, tzinfo=UTC)

    assert time_group(_almaty(6, 20), sunday) is TimeGroup.TODAY
    assert time_group(_almaty(12), sunday) is TimeGroup.LATER
