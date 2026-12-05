"""`IngestEventsUseCase` against the migrated table (story 22-2; BRQ-14 S4 step 3, 4.7): the
upsert sums into one row per dimensions, nullable dimensions included, and concurrent batches
over the same rows finish without a deadlock."""

import asyncio
from datetime import UTC, date, datetime
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import SqlAlchemyUnitOfWork, create_engine, create_session_maker
from app.modules.analytics.application.use_cases.ingest_events import IngestEventsUseCase
from app.modules.analytics.domain.entities import CounterOccurrence
from app.modules.analytics.domain.enums import CounterName, CounterPlatform, EventType
from app.modules.analytics.infrastructure.persistence.sqlalchemy_daily_counter_repository import (
    SqlAlchemyDailyCounterRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import DailyCounterModel
from tests.integration_helpers import run_db_operation

pytestmark = pytest.mark.integration

DAY = date(2026, 12, 5)
NOW = datetime(2026, 12, 5, 10, 5, tzinfo=UTC)
LATER = datetime(2026, 12, 5, 11, 5, tzinfo=UTC)
CATEGORY = UUID("11111111-1111-1111-1111-111111111111")


def _rows() -> list[tuple]:
    async def read(session: AsyncSession) -> list[tuple]:
        result = await session.execute(
            select(
                DailyCounterModel.name,
                DailyCounterModel.platform,
                DailyCounterModel.screen,
                DailyCounterModel.category_id,
                DailyCounterModel.event_type,
                DailyCounterModel.count,
                DailyCounterModel.updated_at,
            ).order_by(DailyCounterModel.id)
        )
        return [tuple(row) for row in result]

    return run_db_operation(read)


def _ingest(
    items: list[CounterOccurrence], now: datetime, platform: CounterPlatform | None
) -> None:
    async def write(session: AsyncSession) -> None:
        use_case = IngestEventsUseCase(
            SqlAlchemyDailyCounterRepository(session),
            SqlAlchemyUnitOfWork(session),
            clock=lambda: now,
        )
        await use_case.execute(items, platform=platform, app_version="1.0.0" if platform else None)

    run_db_operation(write)


def test_a_second_batch_sums_into_the_same_rows(integration_client) -> None:
    hour = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
    items = [
        CounterOccurrence(CounterName.EVENT_VIEW, hour, None, None, None, 2),
        CounterOccurrence(CounterName.SCREEN_VIEW, hour, "feed", None, None, 2),
        CounterOccurrence(CounterName.EVENT_VIEW, hour, None, CATEGORY, EventType.PRIVATE, 2),
    ]
    _ingest(items, NOW, CounterPlatform.IOS)
    _ingest(items, NOW, None)
    _ingest(
        [CounterOccurrence(i.name, hour, i.screen, i.category_id, i.event_type, 3) for i in items],
        LATER,
        CounterPlatform.IOS,
    )

    rows = _rows()
    assert sorted(row[:6] for row in rows if row[1]) == sorted(
        [
            ("event_view", "ios", None, None, None, 5),
            ("screen_view", "ios", "feed", None, None, 5),
            ("event_view", "ios", None, CATEGORY, "private", 5),
        ]
    )
    assert sorted(row[:6] for row in rows if not row[1]) == sorted(
        [
            ("event_view", None, None, None, None, 2),
            ("screen_view", None, "feed", None, None, 2),
            ("event_view", None, None, CATEGORY, "private", 2),
        ]
    )
    assert {row[6] for row in rows if row[1]} == {LATER}


def test_concurrent_batches_over_the_same_rows_do_not_deadlock(integration_client) -> None:
    hour = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
    names = [
        CounterName.EVENT_VIEW,
        CounterName.JOIN,
        CounterName.CONFIRM,
        CounterName.SHARE_OPENED,
    ]
    forward = [CounterOccurrence(name, hour, None, None, None, 1) for name in names]
    backward = list(reversed(forward))

    async def run() -> None:
        settings = get_settings()
        engine = create_engine(
            settings.database_url_async, connect_timeout=settings.database_connect_timeout
        )
        session_maker = create_session_maker(engine)

        async def ingest(items: list[CounterOccurrence]) -> None:
            async with session_maker() as session:
                use_case = IngestEventsUseCase(
                    SqlAlchemyDailyCounterRepository(session),
                    SqlAlchemyUnitOfWork(session),
                    clock=lambda: NOW,
                )
                await use_case.execute(items, platform=CounterPlatform.WEB, app_version="1.0.0")

        try:
            await asyncio.wait_for(
                asyncio.gather(*(ingest(forward if i % 2 else backward) for i in range(10))),
                timeout=30,
            )
        finally:
            await engine.dispose()

    asyncio.run(run())

    assert sorted((row[0], row[5]) for row in _rows()) == sorted((name.value, 10) for name in names)
