from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.domain.entities import (
    CounterFilter,
    DailyCounter,
    DailyCounterKey,
    DailyCounterSum,
    FunnelFilter,
    MetricsOrder,
    MetricsWindow,
)
from app.modules.analytics.domain.enums import CounterName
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


_SORT_COLUMNS: dict[str, Any] = {"day": DailyCounterModel.day, "count": DailyCounterModel.count}


def _funnel_conditions(
    filters: FunnelFilter, names: Collection[CounterName]
) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = [
        DailyCounterModel.day.between(filters.period.first_day, filters.period.last_day),
        DailyCounterModel.name.in_([name.value for name in names]),
    ]
    if filters.platform is not None:
        conditions.append(DailyCounterModel.platform == filters.platform)
    if filters.category_id is not None:
        conditions.append(DailyCounterModel.category_id == filters.category_id)
    if filters.event_type is not None:
        conditions.append(DailyCounterModel.event_type == filters.event_type.value)
    return conditions


def _counter_conditions(filters: CounterFilter) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = [
        DailyCounterModel.day.between(filters.period.first_day, filters.period.last_day)
    ]
    if filters.name is not None:
        conditions.append(DailyCounterModel.name == filters.name.value)
    if filters.platform is not None:
        conditions.append(DailyCounterModel.platform == filters.platform)
    return conditions


def _counter(model: DailyCounterModel) -> DailyCounter:
    return DailyCounter(
        key=DailyCounterKey(
            day=model.day,
            name=CounterName(model.name),
            platform=model.platform,
            app_version=model.app_version,
            screen=model.screen,
            category_id=model.category_id,
            event_type=model.event_type,
        ),
        count=model.count,
    )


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

    async def sum_by_day(
        self, filters: FunnelFilter, names: Collection[CounterName]
    ) -> Sequence[DailyCounterSum]:
        if not names:
            return []
        total = func.sum(DailyCounterModel.count)
        statement = (
            select(DailyCounterModel.day, DailyCounterModel.name, total)
            .where(*_funnel_conditions(filters, names))
            .group_by(DailyCounterModel.day, DailyCounterModel.name)
            .order_by(DailyCounterModel.day, DailyCounterModel.name)
        )
        rows = (await self._session.execute(statement)).all()
        return [
            DailyCounterSum(day=day, name=CounterName(name), total=int(amount))
            for day, name, amount in rows
        ]

    async def list_counters(
        self, filters: CounterFilter, order: MetricsOrder, window: MetricsWindow
    ) -> tuple[list[DailyCounter], int]:
        column = _SORT_COLUMNS[order.sort_key]
        conditions = _counter_conditions(filters)
        total = await self._session.scalar(
            select(func.count()).select_from(DailyCounterModel).where(*conditions)
        )
        statement = (
            select(DailyCounterModel)
            .where(*conditions)
            .order_by(
                column.desc() if order.descending else column.asc(),
                DailyCounterModel.name,
                DailyCounterModel.id,
            )
            .offset(window.offset)
            .limit(window.limit)
            .execution_options(populate_existing=True)
        )
        models = (await self._session.scalars(statement)).all()
        return [_counter(model) for model in models], int(total or 0)
