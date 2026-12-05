from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.paging import sort_admin_query
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.app_configs.domain.entities import AdminAppVersionRecord
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import AppVersionModel


def _record(row: AppVersionModel) -> AdminAppVersionRecord:
    return AdminAppVersionRecord(
        platform=row.platform,
        latest_version=row.latest_version,
        minimum_version=row.minimum_version,
        store_url=row.store_url,
        updated_at=row.updated_at,
    )


class SqlAlchemyAdminAppVersionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_page(
        self, *, sort_key: str, sorting_method: SortingMethod, offset: int, limit: int
    ) -> tuple[list[AdminAppVersionRecord], int]:
        params = PaginationParams(
            page_number=1, limit=limit, sorting_method=sorting_method, sort_key=sort_key
        )
        statement = sort_admin_query(
            select(AppVersionModel), params, {"platform": AppVersionModel.platform}
        )
        total = await self._session.scalar(select(func.count()).select_from(AppVersionModel))
        rows = await self._session.scalars(statement.offset(offset).limit(limit))
        return [_record(row) for row in rows], int(total or 0)

    async def lock_version(self, platform: str) -> AdminAppVersionRecord | None:
        row = await self._session.scalar(
            select(AppVersionModel)
            .where(AppVersionModel.platform == platform)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return None if row is None else _record(row)

    async def update_version(
        self,
        platform: str,
        *,
        latest_version: str,
        minimum_version: str,
        store_url: str | None,
        staff_id: UUID,
        now: datetime,
    ) -> AdminAppVersionRecord:
        row = await self._session.scalar(
            update(AppVersionModel)
            .where(AppVersionModel.platform == platform)
            .values(
                latest_version=latest_version,
                minimum_version=minimum_version,
                store_url=store_url,
                updated_by=staff_id,
                updated_at=now,
            )
            .returning(AppVersionModel)
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise LookupError(f"app_versions has no row for {platform!r}")
        return _record(row)
