from collections.abc import Mapping
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import (
    AppParameterModel,
    AppWorkingCalendarModel,
)


class SqlAlchemyWorkingCalendarRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_overrides(self, first: date, last: date) -> Mapping[date, bool]:
        rows = await self._session.execute(
            select(AppWorkingCalendarModel.day, AppWorkingCalendarModel.is_working_day).where(
                AppWorkingCalendarModel.day.between(first, last)
            )
        )
        return {row.day: row.is_working_day for row in rows}

    async def get_override(self, day: date) -> bool | None:
        return await self._session.scalar(
            select(AppWorkingCalendarModel.is_working_day).where(AppWorkingCalendarModel.day == day)
        )


class SqlAlchemyAppParameterRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_value(self, key: str) -> tuple[str, bool | int] | None:
        row = (
            await self._session.execute(
                select(
                    AppParameterModel.value_type,
                    AppParameterModel.bool_value,
                    AppParameterModel.int_value,
                ).where(AppParameterModel.key == key)
            )
        ).one_or_none()
        if row is None:
            return None
        value = row.bool_value if row.value_type == "bool" else row.int_value
        return row.value_type, value
