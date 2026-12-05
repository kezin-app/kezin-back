"""`ListWeeklyMetricsUseCase` and `ListEventMetricsUseCase` with the shared collect operations
(story 22-7) on in-memory doubles: range and sort validation, the page window, the category in
the request language with its fallback, and `last_recalculated_at`."""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import pytest

from app.common.contracts.catalogs import CatalogItemValue
from app.common.localization.service import reset_locale, set_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.modules.analytics.application.dto import EventMetricsQuery, MetricsListRequest
from app.modules.analytics.application.use_cases.list_event_metrics import (
    ListEventMetricsUseCase,
)
from app.modules.analytics.application.use_cases.list_weekly_metrics import (
    ListWeeklyMetricsUseCase,
)
from app.modules.analytics.domain.entities import (
    EventMetric,
    EventMetricFilter,
    MetricsOrder,
    MetricsPeriod,
    MetricsWindow,
    WeeklyMetric,
)
from app.modules.analytics.domain.enums import EventType, MetricRecordingStatus
from app.modules.analytics.domain.exceptions import AnalyticsRangeInvalidError
from tests.analytics.fakes import NOW, WEEK, make_event_metric

RECALCULATED_AT = datetime(2026, 12, 5, 22, 30, tzinfo=UTC)
FIRST = date(2026, 11, 1)
LAST = date(2026, 12, 31)


class ListingEventMetrics:
    def __init__(self, *metrics: EventMetric) -> None:
        self.metrics = list(metrics)
        self.calls: list[tuple[EventMetricFilter, MetricsOrder, MetricsWindow]] = []

    async def list_metrics(
        self, filters: EventMetricFilter, order: MetricsOrder, window: MetricsWindow
    ) -> tuple[list[EventMetric], int]:
        self.calls.append((filters, order, window))
        return self.metrics, len(self.metrics) + 40


class ListingWeeklyMetrics:
    def __init__(self, *weeks: WeeklyMetric) -> None:
        self.weeks = list(weeks)
        self.calls: list[tuple[MetricsPeriod, MetricsOrder, MetricsWindow]] = []

    async def list_weeks(
        self, period: MetricsPeriod, order: MetricsOrder, window: MetricsWindow
    ) -> tuple[list[WeeklyMetric], int]:
        self.calls.append((period, order, window))
        return self.weeks, len(self.weeks)


class FixedMetricsState:
    def __init__(self, value: datetime | None) -> None:
        self.value = value

    async def get_last_recalculated_at(self) -> datetime | None:
        return self.value


class RecordingCatalogs:
    def __init__(self, *items: CatalogItemValue) -> None:
        self.items = {item.id: item for item in items}
        self.calls: list[tuple[list[UUID], str]] = []

    async def get_categories(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        self.calls.append((list(ids), language))
        return {item_id: self.items[item_id] for item_id in ids if item_id in self.items}


def _request(sort_key: str, *, page_number: int = 1, limit: int = 20) -> MetricsListRequest:
    return MetricsListRequest(
        page_number=page_number, limit=limit, sort_key=sort_key, descending=True
    )


def _weekly_use_case(
    weekly: ListingWeeklyMetrics, state: datetime | None = RECALCULATED_AT
) -> ListWeeklyMetricsUseCase:
    return ListWeeklyMetricsUseCase(weekly, FixedMetricsState(state))  # type: ignore[arg-type]


def _events_use_case(
    metrics: ListingEventMetrics, catalogs: RecordingCatalogs
) -> ListEventMetricsUseCase:
    return ListEventMetricsUseCase(
        metrics,  # type: ignore[arg-type]
        FixedMetricsState(RECALCULATED_AT),
        catalogs,  # type: ignore[arg-type]
    )


def test_the_weekly_list_reads_one_page_of_the_period_and_the_recalculation_time() -> None:
    week = WeeklyMetric(week_start=WEEK, weekly_attended_participations=5, updated_at=NOW)
    weekly = ListingWeeklyMetrics(week)

    page = asyncio.run(
        _weekly_use_case(weekly).execute(
            FIRST, LAST, _request("week_start", page_number=3, limit=10)
        )
    )

    assert page.items == (week,)
    assert page.last_recalculated_at == RECALCULATED_AT
    assert (page.page_number, page.limit, page.total_items) == (3, 10, 1)
    assert weekly.calls == [
        (
            MetricsPeriod(FIRST, LAST),
            MetricsOrder("week_start", descending=True),
            MetricsWindow(offset=20, limit=10),
        )
    ]


def test_an_empty_weekly_list_still_carries_a_null_recalculation_time() -> None:
    page = asyncio.run(
        _weekly_use_case(ListingWeeklyMetrics(), state=None).execute(
            FIRST, LAST, _request("week_start")
        )
    )

    assert page.items == ()
    assert page.last_recalculated_at is None


@pytest.mark.parametrize("sort_key", ["start_at", "weekly_attended_participations"])
def test_the_weekly_list_sorts_by_week_start_only(sort_key: str) -> None:
    weekly = ListingWeeklyMetrics()

    with pytest.raises(InvalidSortKeyError):
        asyncio.run(_weekly_use_case(weekly).execute(FIRST, LAST, _request(sort_key)))

    assert weekly.calls == []


def test_an_invalid_range_is_refused_before_any_read() -> None:
    weekly = ListingWeeklyMetrics()
    metrics = ListingEventMetrics()

    with pytest.raises(AnalyticsRangeInvalidError):
        asyncio.run(_weekly_use_case(weekly).execute(LAST, FIRST, _request("week_start")))
    with pytest.raises(AnalyticsRangeInvalidError):
        asyncio.run(
            _events_use_case(metrics, RecordingCatalogs()).execute(
                EventMetricsQuery(first_day=FIRST, last_day=date(2028, 1, 1)),
                _request("start_at"),
            )
        )

    assert weekly.calls == [] and metrics.calls == []


def test_the_event_list_passes_the_filters_and_names_each_category_once_in_the_locale() -> None:
    category = CatalogItemValue(id=uuid4(), name="Hiking", slug="hiking", is_active=True)
    first = replace(make_event_metric(), category_id=category.id)
    second = replace(make_event_metric(), category_id=category.id)
    metrics = ListingEventMetrics(first, second)
    catalogs = RecordingCatalogs(category)
    query = EventMetricsQuery(
        first_day=FIRST,
        last_day=LAST,
        event_type=EventType.PRIVATE,
        category_id=category.id,
        recording_status=MetricRecordingStatus.RECORDED,
    )

    token = set_locale("en")
    try:
        page = asyncio.run(
            _events_use_case(metrics, catalogs).execute(
                query, _request("fill_rate_percent", page_number=2, limit=5)
            )
        )
    finally:
        reset_locale(token)

    assert [item.metric for item in page.items] == [first, second]
    assert {item.category for item in page.items} == {category}
    assert page.total_items == 42
    assert page.last_recalculated_at == RECALCULATED_AT
    assert catalogs.calls == [([category.id], "en")]
    assert metrics.calls == [
        (
            EventMetricFilter(
                period=MetricsPeriod(FIRST, LAST),
                event_type=EventType.PRIVATE,
                category_id=category.id,
                recording_status=MetricRecordingStatus.RECORDED,
            ),
            MetricsOrder("fill_rate_percent", descending=True),
            MetricsWindow(offset=5, limit=5),
        )
    ]


def test_a_category_the_catalog_no_longer_knows_gets_the_localized_fallback_name() -> None:
    metric = make_event_metric()

    token = set_locale("ru")
    try:
        page = asyncio.run(
            _events_use_case(ListingEventMetrics(metric), RecordingCatalogs()).execute(
                EventMetricsQuery(first_day=FIRST, last_day=LAST), _request("start_at")
            )
        )
    finally:
        reset_locale(token)

    assert page.items[0].category == CatalogItemValue(
        id=metric.category_id, name="Неизвестная категория", slug="", is_active=False
    )


@pytest.mark.parametrize("sort_key", ["week_start", "event_id", "capacity"])
def test_the_event_list_refuses_a_sort_key_outside_the_contract(sort_key: str) -> None:
    metrics = ListingEventMetrics()

    with pytest.raises(InvalidSortKeyError):
        asyncio.run(
            _events_use_case(metrics, RecordingCatalogs()).execute(
                EventMetricsQuery(first_day=FIRST, last_day=LAST), _request(sort_key)
            )
        )

    assert metrics.calls == []
