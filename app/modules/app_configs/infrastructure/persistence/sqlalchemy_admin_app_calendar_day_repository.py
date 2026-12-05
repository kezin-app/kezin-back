from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.paging import sort_admin_query
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.app_configs.domain.entities import AdminCalendarDayRecord
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import (
    AppWorkingCalendarModel,
)


def _record(row: AppWorkingCalendarModel) -> AdminCalendarDayRecord:
    return AdminCalendarDayRecord(
        day=row.day,
        is_working_day=row.is_working_day,
        note=row.note,
        updated_at=row.updated_at,
    )


def _bounds(first: date | None, last: date | None) -> list[Any]:
    conditions: list[Any] = []
    if first is not None:
        conditions.append(AppWorkingCalendarModel.day >= first)
    if last is not None:
        conditions.append(AppWorkingCalendarModel.day <= last)
    return conditions


class SqlAlchemyAdminAppCalendarDayRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_page(
        self,
        *,
        first: date | None,
        last: date | None,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> tuple[list[AdminCalendarDayRecord], int]:
        params = PaginationParams(
            page_number=1, limit=limit, sorting_method=sorting_method, sort_key=sort_key
        )
        conditions = _bounds(first, last)
        statement = sort_admin_query(
            select(AppWorkingCalendarModel).where(*conditions),
            params,
            {"day": AppWorkingCalendarModel.day},
        )
        total = await self._session.scalar(
            select(func.count()).select_from(AppWorkingCalendarModel).where(*conditions)
        )
        rows = await self._session.scalars(statement.offset(offset).limit(limit))
        return [_record(row) for row in rows], int(total or 0)

    async def lock(self, day: date) -> AdminCalendarDayRecord | None:
        row = await self._session.scalar(
            select(AppWorkingCalendarModel)
            .where(AppWorkingCalendarModel.day == day)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return None if row is None else _record(row)

    async def upsert(
        self,
        day: date,
        *,
        is_working_day: bool,
        note: str | None,
        staff_id: UUID,
        now: datetime,
    ) -> AdminCalendarDayRecord:
        values = {
            "is_working_day": is_working_day,
            "note": note,
            "updated_by": staff_id,
            "updated_at": now,
        }
        row = await self._session.scalar(
            insert(AppWorkingCalendarModel)
            .values(day=day, **values)
            .on_conflict_do_update(index_elements=[AppWorkingCalendarModel.day], set_=values)
            .returning(AppWorkingCalendarModel)
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise LookupError(f"app_working_calendar returned no row for {day.isoformat()}")
        return _record(row)
