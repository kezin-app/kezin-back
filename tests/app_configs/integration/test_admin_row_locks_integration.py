"""The admin app_configs repositories lock what they say they lock, over two real connections:
while one transaction holds the lock, a second one times out on the same lock, and gets it once
the first transaction ends (5-6 to 5-10 review follow-up)."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_app_calendar_day_repository import (
    SqlAlchemyAdminAppCalendarDayRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_app_parameter_repository import (
    SqlAlchemyAdminAppParameterRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_app_version_repository import (
    SqlAlchemyAdminAppVersionRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_maintenance_window_repository import (
    SqlAlchemyAdminMaintenanceWindowRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_map_config_repository import (
    SqlAlchemyAdminMapConfigRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import (
    AppMaintenanceWindowModel,
    AppMapConfigModel,
    AppParameterModel,
    AppVersionModel,
    AppWorkingCalendarModel,
)

pytestmark = pytest.mark.integration

EARLIER = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
PARAMETER = "events.synthetic_count"
HOLIDAY = date(2026, 3, 9)
NEW_DAY = date(2026, 5, 4)

Lock = Callable[[AsyncSession], Awaitable[Any]]


async def _seed(maker: async_sessionmaker[AsyncSession]) -> None:
    async with maker() as session:
        session.add_all(
            [
                AppVersionModel(
                    platform="ios",
                    latest_version="1.0.0",
                    minimum_version="1.0.0",
                    store_url="https://store.example.test/ios",
                    updated_at=EARLIER,
                ),
                AppMapConfigModel(
                    id=1,
                    tile_url_template="https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                    attribution_text="© OpenStreetMap contributors",
                    attribution_url="https://www.openstreetmap.org/copyright",
                    min_zoom=1,
                    max_zoom=19,
                    default_center_lat=Decimal("43.236392"),
                    default_center_lng=Decimal("76.945728"),
                ),
                AppParameterModel(
                    key=PARAMETER,
                    value_type="int",
                    int_value=3,
                    description="Synthetic integer parameter.",
                    updated_at=EARLIER,
                ),
                AppWorkingCalendarModel(
                    day=HOLIDAY, is_working_day=False, note="Holiday", updated_at=EARLIER
                ),
                AppMaintenanceWindowModel(id=1, updated_at=EARLIER),
            ]
        )
        await session.commit()


LOCKS: dict[str, Lock] = {
    "version": lambda session: SqlAlchemyAdminAppVersionRepository(session).lock_version("ios"),
    "map_config": lambda session: SqlAlchemyAdminMapConfigRepository(session).lock(),
    "parameter": lambda session: SqlAlchemyAdminAppParameterRepository(session).lock(PARAMETER),
    "calendar_day": lambda session: SqlAlchemyAdminAppCalendarDayRepository(session).lock(HOLIDAY),
    "maintenance": lambda session: SqlAlchemyAdminMaintenanceWindowRepository(session).lock(),
}


async def _lock_with_timeout(session: AsyncSession, lock: Lock) -> Any:
    await session.execute(text("SET LOCAL lock_timeout = '200ms'"))
    return await lock(session)


@pytest.mark.parametrize("name", sorted(LOCKS))
def test_a_held_row_lock_blocks_a_second_transaction_until_the_first_ends(
    integration_session_maker: async_sessionmaker[AsyncSession], name: str
) -> None:
    lock = LOCKS[name]

    async def scenario() -> None:
        await _seed(integration_session_maker)
        async with integration_session_maker() as holder, integration_session_maker() as waiter:
            assert await lock(holder) is not None

            with pytest.raises(DBAPIError, match="lock timeout"):
                await _lock_with_timeout(waiter, lock)
            await waiter.rollback()

            await holder.rollback()
            assert await _lock_with_timeout(waiter, lock) is not None
            await waiter.rollback()

    asyncio.run(scenario())


def test_two_first_saves_of_one_day_run_one_after_the_other(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    """A day with no row: the second lock waits until the first transaction commits its insert,
    then returns that row, so the second save audits it as `before`."""

    async def scenario() -> None:
        async with integration_session_maker() as first, integration_session_maker() as second:
            first_repository = SqlAlchemyAdminAppCalendarDayRepository(first)
            second_repository = SqlAlchemyAdminAppCalendarDayRepository(second)
            staff_id = uuid4()

            assert await first_repository.lock(NEW_DAY) is None
            await first_repository.upsert(
                NEW_DAY, is_working_day=False, note="First", staff_id=staff_id, now=NOW
            )

            waiting = asyncio.create_task(second_repository.lock(NEW_DAY))
            await asyncio.sleep(0.3)
            assert not waiting.done()

            await first.commit()
            before = await asyncio.wait_for(waiting, timeout=5)

            assert before is not None
            assert (before.day, before.is_working_day, before.note) == (NEW_DAY, False, "First")
            await second.rollback()

    asyncio.run(scenario())
