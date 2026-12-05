"""`admin_analytics_get_funnel` on an in-memory counter repository (BRQ-14 4.1, R13, AC14)."""

import asyncio
from collections.abc import Collection, Sequence
from datetime import date
from uuid import UUID

import pytest

from app.modules.analytics.application.dto import FunnelQuery
from app.modules.analytics.application.use_cases.get_funnel import GetFunnelUseCase
from app.modules.analytics.domain.entities import (
    DailyCounterSum,
    FunnelFilter,
    FunnelSteps,
    MetricsPeriod,
)
from app.modules.analytics.domain.enums import CounterName, EventType
from app.modules.analytics.domain.exceptions import AnalyticsRangeInvalidError

CATEGORY = UUID("00000000-0000-4000-8000-0000000000c1")


class RecordingCounterRepository:
    def __init__(self, sums: Sequence[DailyCounterSum] = ()) -> None:
        self.sums = list(sums)
        self.calls: list[tuple[FunnelFilter, tuple[CounterName, ...]]] = []

    async def sum_by_day(
        self, filters: FunnelFilter, names: Collection[CounterName]
    ) -> Sequence[DailyCounterSum]:
        self.calls.append((filters, tuple(names)))
        return self.sums


def test_the_filters_and_the_four_names_reach_the_repository() -> None:
    repository = RecordingCounterRepository(
        [
            DailyCounterSum(date(2026, 11, 2), CounterName.EVENT_VIEW, 12),
            DailyCounterSum(date(2026, 11, 2), CounterName.JOIN, 3),
        ]
    )
    query = FunnelQuery(
        first_day=date(2026, 11, 1),
        last_day=date(2026, 11, 30),
        platform="ios",
        category_id=CATEGORY,
        event_type=EventType.PUBLIC,
    )

    funnel = asyncio.run(GetFunnelUseCase(repository).execute(query))  # type: ignore[arg-type]

    filters, names = repository.calls[0]
    assert filters == FunnelFilter(
        period=MetricsPeriod(date(2026, 11, 1), date(2026, 11, 30)),
        platform="ios",
        category_id=CATEGORY,
        event_type=EventType.PUBLIC,
    )
    assert set(names) == {
        CounterName.EVENT_VIEW,
        CounterName.JOIN,
        CounterName.CONFIRM,
        CounterName.ATTEND,
    }
    assert funnel.totals == FunnelSteps(view=12, join=3)


@pytest.mark.parametrize(
    ("first_day", "last_day"),
    [(date(2026, 11, 2), date(2026, 11, 1)), (date(2025, 1, 1), date(2026, 2, 6))],
)
def test_an_invalid_range_is_refused_before_any_read(first_day: date, last_day: date) -> None:
    repository = RecordingCounterRepository()

    with pytest.raises(AnalyticsRangeInvalidError):
        asyncio.run(
            GetFunnelUseCase(repository).execute(  # type: ignore[arg-type]
                FunnelQuery(first_day=first_day, last_day=last_day)
            )
        )

    assert repository.calls == []
