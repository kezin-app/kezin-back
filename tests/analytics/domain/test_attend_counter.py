"""The `attend` row and the Asia/Almaty day (BRQ-14 A11; Q-ANALYTICS-1; analytics.md §2.1)."""

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from app.modules.analytics.domain.enums import CounterName
from app.modules.analytics.domain.rules.almaty_day import almaty_day
from app.modules.analytics.domain.rules.attend_counter import attend_counter_key


@pytest.mark.parametrize(
    ("moment", "day"),
    [
        (datetime(2026, 12, 10, 18, 59, tzinfo=UTC), date(2026, 12, 10)),  # 23:59 in Almaty
        (datetime(2026, 12, 10, 19, 0, tzinfo=UTC), date(2026, 12, 11)),  # 00:00 in Almaty
        (datetime(2026, 12, 31, 20, 30, tzinfo=UTC), date(2027, 1, 1)),
    ],
)
def test_the_day_is_the_asia_almaty_calendar_day(moment: datetime, day: date) -> None:
    assert almaty_day(moment) == day


def test_a_naive_moment_is_refused() -> None:
    with pytest.raises(ValueError, match="aware"):
        almaty_day(datetime(2026, 12, 10, 12, 0))  # noqa: DTZ001


def test_the_attend_row_has_the_start_day_the_category_and_the_type_and_no_client_dimension() -> (
    None
):
    category_id = uuid4()

    key = attend_counter_key(
        start_at=datetime(2026, 12, 10, 21, 0, tzinfo=UTC),
        category_id=category_id,
        event_type="private",
    )

    assert (key.day, key.name, key.category_id, key.event_type) == (
        date(2026, 12, 11),
        CounterName.ATTEND,
        category_id,
        "private",
    )
    assert (key.platform, key.app_version, key.screen) == (None, None, None)
