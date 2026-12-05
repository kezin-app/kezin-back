from datetime import UTC, date, datetime, timedelta, timezone
from uuid import UUID

import pytest

from app.modules.analytics.domain.entities import CounterOccurrence
from app.modules.analytics.domain.enums import CounterName, CounterPlatform, EventType
from app.modules.analytics.domain.exceptions import AnalyticsBatchInvalidError
from app.modules.analytics.domain.rules.ingest_batch import (
    aggregate_batch,
    almaty_day,
    counter_sort_key,
)

NOW = datetime(2026, 12, 5, 10, 37, 12, tzinfo=UTC)
HOUR = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
CATEGORY = UUID("11111111-1111-1111-1111-111111111111")


def _item(
    name: CounterName = CounterName.EVENT_VIEW,
    *,
    hour: datetime = HOUR,
    screen: str | None = None,
    category_id: UUID | None = None,
    event_type: EventType | None = None,
    count: int = 1,
) -> CounterOccurrence:
    return CounterOccurrence(name, hour, screen, category_id, event_type, count)


def _aggregate(*items: CounterOccurrence):
    return aggregate_batch(items, platform=CounterPlatform.IOS, app_version="1.2.3", now=NOW)


def _invalid_field(*items: CounterOccurrence) -> str:
    with pytest.raises(AnalyticsBatchInvalidError) as raised:
        _aggregate(*items)
    assert raised.value.code == "ANALYTICS_BATCH_INVALID"
    return raised.value.details["field_errors"][0]["field_name"]


def test_almaty_day_is_utc_plus_five() -> None:
    assert almaty_day(datetime(2026, 12, 5, 18, 0, tzinfo=UTC)) == date(2026, 12, 5)
    assert almaty_day(datetime(2026, 12, 5, 19, 0, tzinfo=UTC)) == date(2026, 12, 6)


def test_items_with_the_same_dimensions_are_summed() -> None:
    increments = _aggregate(_item(count=2), _item(count=3), _item(CounterName.JOIN))

    assert [(i.key.name, i.count) for i in increments] == [
        (CounterName.EVENT_VIEW, 5),
        (CounterName.JOIN, 1),
    ]
    key = increments[0].key
    assert (key.day, key.platform, key.app_version) == (
        date(2026, 12, 5),
        CounterPlatform.IOS,
        "1.2.3",
    )


def test_different_hours_of_one_almaty_day_share_a_row() -> None:
    early = datetime(2026, 12, 4, 19, 0, tzinfo=UTC)  # 00:00 on 5 December in Almaty
    increments = _aggregate(_item(hour=early), _item(hour=HOUR))

    assert len(increments) == 1
    assert increments[0].count == 2


def test_increments_are_sorted_by_key_with_null_dimensions_first() -> None:
    increments = _aggregate(
        _item(CounterName.SCREEN_VIEW, screen="feed"),
        _item(category_id=CATEGORY, event_type=EventType.PUBLIC),
        _item(),
        _item(CounterName.SCREEN_VIEW, screen="event_detail"),
    )

    keys = [counter_sort_key(i.key) for i in increments]
    assert keys == sorted(keys)
    assert [i.key.screen for i in increments if i.key.name is CounterName.SCREEN_VIEW] == [
        "event_detail",
        "feed",
    ]
    assert [i.key.category_id for i in increments if i.key.name is CounterName.EVENT_VIEW] == [
        None,
        CATEGORY,
    ]


def test_current_hour_and_exactly_48_hours_back_are_accepted() -> None:
    current = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
    assert len(_aggregate(_item(hour=current), _item(hour=current - timedelta(hours=48)))) == 2


@pytest.mark.parametrize(
    "hour",
    [
        datetime(2026, 12, 5, 11, 0, tzinfo=UTC),  # the next hour
        datetime(2026, 12, 3, 9, 0, tzinfo=UTC),  # 49 hours back
        datetime(2026, 12, 5, 9, 30, tzinfo=UTC),  # not on the hour
        datetime(2026, 12, 5, 9, 0, 1, tzinfo=UTC),
        datetime(2026, 12, 5, 9, 0, 0, 5, tzinfo=UTC),
        datetime(2026, 12, 5, 14, 0, tzinfo=timezone(timedelta(hours=5, minutes=30))),
        datetime(2026, 12, 5, 9, 0),  # no offset
    ],
)
def test_a_bad_hour_rejects_the_batch(hour: datetime) -> None:
    assert _invalid_field(_item(), _item(hour=hour)) == "events.1.hour"


def test_an_hour_with_another_offset_on_a_utc_hour_is_accepted() -> None:
    almaty_hour = datetime(2026, 12, 5, 14, 0, tzinfo=timezone(timedelta(hours=5)))
    assert _aggregate(_item(hour=almaty_hour))[0].count == 1


def test_screen_is_only_for_screen_view() -> None:
    assert _invalid_field(_item(CounterName.JOIN, screen="feed")) == "events.0.screen"


def test_attend_is_never_accepted_from_a_client() -> None:
    assert _invalid_field(_item(CounterName.ATTEND)) == "events.0.name"


@pytest.mark.parametrize("version", ["12345678901.12345678901.1", "1.2.\u0663"])
def test_an_app_version_the_column_cannot_hold_is_refused(version: str) -> None:
    with pytest.raises(AnalyticsBatchInvalidError) as raised:
        aggregate_batch([_item()], platform=None, app_version=version, now=NOW)
    assert raised.value.details["field_errors"][0]["field_name"] == "X-App-Version"
