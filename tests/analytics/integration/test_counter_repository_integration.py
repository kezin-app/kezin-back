"""`SqlAlchemyCounterRepository.add_counts` against the migrated table (story 22-2; BRQ-14 S4
step 3, 4.7): the upsert sums into one row per dimensions, nullable dimensions included, and
concurrent batches over the same rows finish without a deadlock."""

import asyncio
from datetime import UTC, date, datetime
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import SqlAlchemyUnitOfWork, create_engine, create_session_maker
from app.modules.analytics.application.use_cases.ingest_events import IngestEventsUseCase
from app.modules.analytics.domain.entities import (
    CounterIncrement,
    CounterKey,
    CounterOccurrence,
)
from app.modules.analytics.domain.enums import CounterName, CounterPlatform, EventType
from app.modules.analytics.infrastructure.persistence.sqlalchemy_counter_repository import (
    SqlAlchemyCounterRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import DailyCounterModel
from tests.integration_helpers import run_db_operation

pytestmark = pytest.mark.integration

DAY = date(2026, 12, 5)
NOW = datetime(2026, 12, 5, 10, 5, tzinfo=UTC)
LATER = datetime(2026, 12, 5, 11, 5, tzinfo=UTC)
CATEGORY = UUID("11111111-1111-1111-1111-111111111111")


def _key(
    name: CounterName = CounterName.EVENT_VIEW,
    *,
    platform: CounterPlatform | None = CounterPlatform.IOS,
    screen: str | None = None,
    category_id: UUID | None = None,
    event_type: EventType | None = None,
) -> CounterKey:
    return CounterKey(
        DAY, name, platform, "1.0.0" if platform else None, screen, category_id, event_type
    )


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


def _add(increments: list[CounterIncrement], updated_at: datetime) -> None:
    async def write(session: AsyncSession) -> None:
        await SqlAlchemyCounterRepository(session).add_counts(increments, updated_at=updated_at)
        await session.commit()

    run_db_operation(write)


def test_add_counts_inserts_then_sums_into_the_same_row(integration_client) -> None:
    keys = [
        _key(),
        _key(platform=None),
        _key(CounterName.SCREEN_VIEW, screen="feed"),
        _key(category_id=CATEGORY, event_type=EventType.PRIVATE),
    ]
    _add([CounterIncrement(key, 2) for key in keys], NOW)
    _add([CounterIncrement(key, 3) for key in keys], LATER)

    rows = _rows()
    assert [row[:6] for row in rows] == [
        ("event_view", "ios", None, None, None, 5),
        ("event_view", None, None, None, None, 5),
        ("screen_view", "ios", "feed", None, None, 5),
        ("event_view", "ios", None, CATEGORY, "private", 5),
    ]
    assert {row[6] for row in rows} == {LATER}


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
                    SqlAlchemyCounterRepository(session),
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
