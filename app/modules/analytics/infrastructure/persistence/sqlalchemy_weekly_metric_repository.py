from datetime import date, datetime
from typing import Final

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.domain.entities import (
    MetricsOrder,
    MetricsPeriod,
    MetricsWindow,
    WeeklyMetric,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import WeeklyMetricModel

_WEEK_LOCK_PREFIX: Final = "analytics.weekly_metrics:"


class SqlAlchemyWeeklyMetricRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_week(self, week_start: date) -> None:
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"{_WEEK_LOCK_PREFIX}{week_start.isoformat()}"},
        )

    async def get(self, week_start: date) -> int | None:
        value: int | None = await self._session.scalar(
            select(WeeklyMetricModel.weekly_attended_participations).where(
                WeeklyMetricModel.week_start == week_start
            )
        )
        return value

    async def save(
        self, week_start: date, weekly_attended_participations: int, now: datetime
    ) -> None:
        statement = insert(WeeklyMetricModel).values(
            week_start=week_start,
            weekly_attended_participations=weekly_attended_participations,
            updated_at=now,
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[WeeklyMetricModel.week_start],
                set_={
                    "weekly_attended_participations": weekly_attended_participations,
                    "updated_at": now,
                },
            )
        )

    async def list_weeks(
        self, period: MetricsPeriod, order: MetricsOrder, window: MetricsWindow
    ) -> tuple[list[WeeklyMetric], int]:
        in_period = (
            WeeklyMetricModel.week_start >= period.first_day,
            WeeklyMetricModel.week_start <= period.last_day,
        )
        total = await self._session.scalar(
            select(func.count()).select_from(WeeklyMetricModel).where(*in_period)
        )
        column = WeeklyMetricModel.week_start
        rows = await self._session.execute(
            select(
                WeeklyMetricModel.week_start,
                WeeklyMetricModel.weekly_attended_participations,
                WeeklyMetricModel.updated_at,
            )
            .where(*in_period)
            .order_by(column.desc() if order.descending else column.asc())
            .offset(window.offset)
            .limit(window.limit)
        )
        return [
            WeeklyMetric(
                week_start=week_start,
                weekly_attended_participations=value,
                updated_at=updated_at,
            )
            for week_start, value, updated_at in rows
        ], int(total or 0)
