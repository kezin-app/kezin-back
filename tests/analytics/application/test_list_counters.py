"""`admin_analytics_list_counters` on an in-memory counter repository (BRQ-14 S4 step 3)."""

import asyncio
from datetime import date

import pytest

from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.analytics.application.dto import CounterQuery
from app.modules.analytics.application.use_cases.list_counters import ListCountersUseCase
from app.modules.analytics.domain.entities import (
    CounterFilter,
    DailyCounter,
    DailyCounterKey,
    MetricsOrder,
    MetricsPeriod,
    MetricsWindow,
)
from app.modules.analytics.domain.enums import CounterName
from app.modules.analytics.domain.exceptions import AnalyticsRangeInvalidError

ROW = DailyCounter(DailyCounterKey(day=date(2026, 11, 2), name=CounterName.JOIN), 4)


class RecordingCounterRepository:
    def __init__(self) -> None:
        self.calls: list[tuple[CounterFilter, MetricsOrder, MetricsWindow]] = []

    async def list_counters(
        self, filters: CounterFilter, order: MetricsOrder, window: MetricsWindow
    ) -> tuple[list[DailyCounter], int]:
        self.calls.append((filters, order, window))
        return [ROW], 41


def _params(sort_key: str = "day", page_number: int = 3, limit: int = 20) -> PaginationParams:
    return PaginationParams(
        page_number=page_number,
        limit=limit,
        sorting_method=SortingMethod.ASC,
        sort_key=sort_key,
    )


def test_the_page_window_filters_and_order_reach_the_repository() -> None:
    repository = RecordingCounterRepository()
    query = CounterQuery(
        first_day=date(2026, 11, 1),
        last_day=date(2026, 11, 30),
        name=CounterName.JOIN,
        platform="android",
    )

    page = asyncio.run(ListCountersUseCase(repository).execute(query, _params("count")))  # type: ignore[arg-type]

    assert repository.calls == [
        (
            CounterFilter(
                period=MetricsPeriod(date(2026, 11, 1), date(2026, 11, 30)),
                name=CounterName.JOIN,
                platform="android",
            ),
            MetricsOrder(sort_key="count", descending=False),
            MetricsWindow(offset=40, limit=20),
        )
    ]
    assert page.items == (ROW,)
    assert (page.page_number, page.limit, page.total_items) == (3, 20, 41)


def test_an_unknown_sort_key_is_refused_before_any_read() -> None:
    repository = RecordingCounterRepository()

    with pytest.raises(InvalidSortKeyError):
        asyncio.run(
            ListCountersUseCase(repository).execute(  # type: ignore[arg-type]
                CounterQuery(first_day=date(2026, 11, 1), last_day=date(2026, 11, 2)),
                _params("screen"),
            )
        )

    assert repository.calls == []


def test_the_range_is_checked_before_the_sort_key() -> None:
    repository = RecordingCounterRepository()

    with pytest.raises(AnalyticsRangeInvalidError):
        asyncio.run(
            ListCountersUseCase(repository).execute(  # type: ignore[arg-type]
                CounterQuery(first_day=date(2026, 11, 2), last_day=date(2026, 11, 1)),
                _params("screen"),
            )
        )

    assert repository.calls == []
