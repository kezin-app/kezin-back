from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.domain.entities import DailyCounterKey
from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import DailyCounterModel

# The expressions of `uq_analytics_daily_counters_dims` in index order: `ON CONFLICT` infers the
# unique expression index only when they match it exactly.
_DIMENSIONS_INDEX = (
    DailyCounterModel.day,
    DailyCounterModel.name,
    text("coalesce(platform, '')"),
    text("coalesce(app_version, '')"),
    text("coalesce(screen, '')"),
    text("coalesce(category_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
    text("coalesce(event_type, '')"),
)


def _values(key: DailyCounterKey) -> dict[str, Any]:
    return {
        "day": key.day,
        "name": key.name.value,
        "platform": key.platform,
        "app_version": key.app_version,
        "screen": key.screen,
        "category_id": key.category_id,
        "event_type": key.event_type,
    }


def _matches(key: DailyCounterKey) -> ColumnElement[bool]:
    conditions: list[ColumnElement[bool]] = []
    for column_name, value in _values(key).items():
        column = getattr(DailyCounterModel, column_name)
        conditions.append(column.is_(None) if value is None else column == value)
    return and_(*conditions)


class SqlAlchemyDailyCounterRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, key: DailyCounterKey, amount: int, *, now: datetime) -> None:
        statement = insert(DailyCounterModel).values(**_values(key), count=amount, updated_at=now)
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=list(_DIMENSIONS_INDEX),
                set_={
                    "count": DailyCounterModel.count + statement.excluded.count,
                    "updated_at": statement.excluded.updated_at,
                },
            )
        )

    async def subtract_if_possible(
        self, key: DailyCounterKey, amount: int, *, now: datetime
    ) -> bool:
        result = await self._session.execute(
            update(DailyCounterModel)
            .where(_matches(key), DailyCounterModel.count >= amount)
            .values(count=DailyCounterModel.count - amount, updated_at=now)
            .returning(DailyCounterModel.id)
        )
        return result.first() is not None
