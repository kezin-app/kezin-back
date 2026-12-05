from collections.abc import Collection, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Final

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.domain.entities import KzDailyCount
from app.modules.analytics.domain.interfaces.repositories import KzCountRepository
from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import (
    DailyCounterModel,
    KzDailyCountModel,
    KzMonthlyCountModel,
    ThresholdAlertModel,
)

_ALERT_LOCK_KEY: Final = "analytics.threshold_alerts"


class SqlAlchemyKzCountRepository(KzCountRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_daily_days(self, first: date, last: date) -> Collection[date]:
        rows = await self._session.scalars(
            select(KzDailyCountModel.day).where(KzDailyCountModel.day.between(first, last))
        )
        return set(rows.all())

    async def sum_counter(self, day: date, name: str, screen: str) -> int | None:
        total = await self._session.scalar(
            select(func.sum(DailyCounterModel.count)).where(
                DailyCounterModel.day == day,
                DailyCounterModel.name == name,
                DailyCounterModel.screen == screen,
            )
        )
        return None if total is None else int(total)

    async def upsert_daily(self, count: KzDailyCount, computed_at: datetime) -> None:
        statement = insert(KzDailyCountModel).values(
            day=count.day,
            count=count.count,
            guest_estimate=count.guest_estimate,
            method_version=count.method_version,
            computed_at=computed_at,
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[KzDailyCountModel.day],
                set_={
                    "count": statement.excluded.count,
                    "guest_estimate": statement.excluded.guest_estimate,
                    "method_version": statement.excluded.method_version,
                    "computed_at": statement.excluded.computed_at,
                },
            )
        )

    async def list_daily(self, first: date, last: date) -> Sequence[KzDailyCount]:
        rows = await self._session.scalars(
            select(KzDailyCountModel)
            .where(KzDailyCountModel.day.between(first, last))
            .order_by(KzDailyCountModel.day)
        )
        return [
            KzDailyCount(
                day=row.day,
                count=row.count,
                guest_estimate=row.guest_estimate,
                method_version=row.method_version,
            )
            for row in rows.all()
        ]

    async def list_latest_daily_counts(self, limit: int) -> Sequence[int]:
        rows = await self._session.scalars(
            select(KzDailyCountModel.count).order_by(KzDailyCountModel.day.desc()).limit(limit)
        )
        return list(rows.all())

    async def has_monthly(self, month: str) -> bool:
        found = await self._session.scalar(
            select(KzMonthlyCountModel.month).where(KzMonthlyCountModel.month == month)
        )
        return found is not None

    async def upsert_monthly(
        self,
        month: str,
        unique_users: int,
        average_daily: Decimal,
        method_version: str,
        computed_at: datetime,
    ) -> None:
        statement = insert(KzMonthlyCountModel).values(
            month=month,
            unique_users=unique_users,
            average_daily=average_daily,
            method_version=method_version,
            computed_at=computed_at,
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[KzMonthlyCountModel.month],
                set_={
                    "unique_users": statement.excluded.unique_users,
                    "average_daily": statement.excluded.average_daily,
                    "method_version": statement.excluded.method_version,
                    "computed_at": statement.excluded.computed_at,
                },
            )
        )

    async def lock_alerts(self) -> None:
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": _ALERT_LOCK_KEY},
        )

    async def get_last_alerted_at(self, kind: str) -> datetime | None:
        return await self._session.scalar(
            select(func.max(ThresholdAlertModel.alerted_at)).where(ThresholdAlertModel.kind == kind)
        )

    async def add_alert(self, kind: str, measured_value: Decimal, alerted_at: datetime) -> None:
        self._session.add(
            ThresholdAlertModel(kind=kind, measured_value=measured_value, alerted_at=alerted_at)
        )
        await self._session.flush()
