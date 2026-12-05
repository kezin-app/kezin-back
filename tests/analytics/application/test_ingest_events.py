import asyncio
from datetime import UTC, datetime

import pytest

from app.modules.analytics.application.use_cases.ingest_events import IngestEventsUseCase
from app.modules.analytics.domain.entities import CounterOccurrence, DailyCounterKey
from app.modules.analytics.domain.enums import CounterName, CounterPlatform
from app.modules.analytics.domain.exceptions import AnalyticsBatchInvalidError

NOW = datetime(2026, 12, 5, 10, 5, tzinfo=UTC)
HOUR = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


class CountersFake:
    def __init__(self) -> None:
        self.calls: list[tuple[DailyCounterKey, int, datetime]] = []

    async def add(self, key: DailyCounterKey, amount: int, *, now: datetime) -> None:
        self.calls.append((key, amount, now))

    async def subtract_if_possible(
        self, key: DailyCounterKey, amount: int, *, now: datetime
    ) -> bool:
        raise AssertionError("not used")


class UnitOfWorkFake:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        raise AssertionError("not used")


def _use_case() -> tuple[IngestEventsUseCase, CountersFake, UnitOfWorkFake]:
    counters, unit_of_work = CountersFake(), UnitOfWorkFake()
    return IngestEventsUseCase(counters, unit_of_work, clock=lambda: NOW), counters, unit_of_work


def test_a_valid_batch_is_added_once_and_committed() -> None:
    use_case, counters, unit_of_work = _use_case()

    asyncio.run(
        use_case.execute(
            [CounterOccurrence(CounterName.JOIN, HOUR, None, None, None, 4)],
            platform=CounterPlatform.ANDROID,
            app_version="2.0.0",
        )
    )

    [(key, amount, now)] = counters.calls
    assert (key.name, key.platform, key.app_version, amount) == (
        CounterName.JOIN,
        "android",
        "2.0.0",
        4,
    )
    assert now == NOW
    assert unit_of_work.commits == 1


def test_an_invalid_item_writes_nothing() -> None:
    use_case, counters, unit_of_work = _use_case()

    with pytest.raises(AnalyticsBatchInvalidError):
        asyncio.run(
            use_case.execute(
                [
                    CounterOccurrence(CounterName.JOIN, HOUR, None, None, None, 1),
                    CounterOccurrence(CounterName.JOIN, HOUR, "feed", None, None, 1),
                ],
                platform=None,
                app_version=None,
            )
        )

    assert counters.calls == []
    assert unit_of_work.commits == 0
