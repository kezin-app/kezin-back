from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.paging import sort_admin_query
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.app_configs.domain.entities import AdminAppParameterRecord
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import AppParameterModel


def _record(row: AppParameterModel) -> AdminAppParameterRecord:
    return AdminAppParameterRecord(
        key=row.key,
        value_type=row.value_type,
        bool_value=row.bool_value,
        int_value=row.int_value,
        description=row.description,
        updated_at=row.updated_at,
    )


class SqlAlchemyAdminAppParameterRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_page(
        self, *, sort_key: str, sorting_method: SortingMethod, offset: int, limit: int
    ) -> tuple[list[AdminAppParameterRecord], int]:
        params = PaginationParams(
            page_number=1, limit=limit, sorting_method=sorting_method, sort_key=sort_key
        )
        statement = sort_admin_query(
            select(AppParameterModel), params, {"key": AppParameterModel.key}
        )
        total = await self._session.scalar(select(func.count()).select_from(AppParameterModel))
        rows = await self._session.scalars(statement.offset(offset).limit(limit))
        return [_record(row) for row in rows], int(total or 0)

    async def lock(self, key: str) -> AdminAppParameterRecord | None:
        row = await self._session.scalar(
            select(AppParameterModel)
            .where(AppParameterModel.key == key)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return None if row is None else _record(row)

    async def update(
        self,
        key: str,
        *,
        bool_value: bool | None,
        int_value: int | None,
        staff_id: UUID,
        now: datetime,
    ) -> AdminAppParameterRecord:
        row = await self._session.scalar(
            update(AppParameterModel)
            .where(AppParameterModel.key == key)
            .values(
                bool_value=bool_value,
                int_value=int_value,
                updated_by=staff_id,
                updated_at=now,
            )
            .returning(AppParameterModel)
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise LookupError(f"app_parameters has no row for {key!r}")
        return _record(row)
