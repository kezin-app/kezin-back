"""app_configs repositories and readers over PostgreSQL (retro P2: one real-database test per
repository method). Every test works in one session and rolls it back."""

from collections.abc import Awaitable, Callable
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.app_config import AppConfigValueTypeError, UnknownAppConfigKeyError
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import (
    AppParameterModel,
    AppWorkingCalendarModel,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAppParameterRepository,
    SqlAlchemyWorkingCalendarRepository,
)
from app.modules.app_configs.public.app_config_reader import AppConfigsAppConfigReader
from app.modules.app_configs.public.working_day_calendar_reader import (
    AppConfigsWorkingDayCalendarReader,
)
from tests.integration_helpers import run_db_operation

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("integration_settings")]

ALMATY = ZoneInfo("Asia/Almaty")


def _rolled_back(test: Callable[[AsyncSession], Awaitable[None]]) -> None:
    async def run(session: AsyncSession) -> None:
        try:
            await test(session)
        finally:
            await session.rollback()

    run_db_operation(run)


def _day(day: date, is_working_day: bool) -> AppWorkingCalendarModel:
    return AppWorkingCalendarModel(day=day, is_working_day=is_working_day, note="synthetic")


def test_list_overrides_returns_only_the_days_inside_the_range() -> None:
    async def scenario(session: AsyncSession) -> None:
        session.add_all(
            [
                _day(date(2031, 3, 3), False),
                _day(date(2031, 3, 8), True),
                _day(date(2031, 4, 1), False),
            ]
        )
        await session.flush()

        found = await SqlAlchemyWorkingCalendarRepository(session).list_overrides(
            date(2031, 3, 1), date(2031, 3, 31)
        )

        assert found == {date(2031, 3, 3): False, date(2031, 3, 8): True}

    _rolled_back(scenario)


def test_get_override_returns_the_value_or_none() -> None:
    async def scenario(session: AsyncSession) -> None:
        session.add(_day(date(2031, 3, 3), False))
        await session.flush()
        repository = SqlAlchemyWorkingCalendarRepository(session)

        assert await repository.get_override(date(2031, 3, 3)) is False
        assert await repository.get_override(date(2031, 3, 4)) is None

    _rolled_back(scenario)


def test_get_value_returns_type_and_value_for_both_types() -> None:
    async def scenario(session: AsyncSession) -> None:
        session.add_all(
            [
                AppParameterModel(
                    key="t.flag", value_type="bool", bool_value=False, description="synthetic"
                ),
                AppParameterModel(
                    key="t.count", value_type="int", int_value=9, description="synthetic"
                ),
            ]
        )
        await session.flush()
        repository = SqlAlchemyAppParameterRepository(session)

        assert await repository.get_value("t.flag") == ("bool", False)
        assert await repository.get_value("t.count") == ("int", 9)
        assert await repository.get_value("t.none") is None

    _rolled_back(scenario)


def test_the_readers_work_over_the_real_tables() -> None:
    async def scenario(session: AsyncSession) -> None:
        session.add_all(
            [
                _day(date(2031, 3, 4), False),
                AppParameterModel(
                    key="t.flag", value_type="bool", bool_value=True, description="synthetic"
                ),
            ]
        )
        await session.flush()
        calendar = AppConfigsWorkingDayCalendarReader(SqlAlchemyWorkingCalendarRepository(session))
        parameters = AppConfigsAppConfigReader(SqlAlchemyAppParameterRepository(session))

        monday = datetime(2031, 3, 3, 10, 0, tzinfo=ALMATY)
        assert await calendar.add_working_days(monday, 1) == datetime(
            2031, 3, 5, 10, 0, tzinfo=ALMATY
        )
        assert await calendar.is_working_day(date(2031, 3, 4)) is False
        assert await parameters.get_bool("t.flag") is True
        with pytest.raises(UnknownAppConfigKeyError):
            await parameters.get_bool("t.missing")
        with pytest.raises(AppConfigValueTypeError):
            await parameters.get_int("t.flag")

    _rolled_back(scenario)
