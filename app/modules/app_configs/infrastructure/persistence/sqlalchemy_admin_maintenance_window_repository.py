from datetime import datetime
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.app_configs.domain.entities import AdminMaintenanceWindowRecord
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import (
    AppMaintenanceWindowModel,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_repositories import (
    SINGLE_ROW_ID,
    maintenance_window_row,
    missing_single_row,
)


def _record(row: AppMaintenanceWindowModel) -> AdminMaintenanceWindowRecord:
    return AdminMaintenanceWindowRecord(
        starts_at=row.starts_at, ends_at=row.ends_at, updated_at=row.updated_at
    )


class SqlAlchemyAdminMaintenanceWindowRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self) -> AdminMaintenanceWindowRecord:
        return _record(await maintenance_window_row(self._session))

    async def lock(self) -> AdminMaintenanceWindowRecord:
        return _record(await maintenance_window_row(self._session, for_update=True))

    async def update(
        self,
        *,
        starts_at: datetime | None,
        ends_at: datetime | None,
        staff_id: UUID,
        now: datetime,
    ) -> AdminMaintenanceWindowRecord:
        row = await self._session.scalar(
            update(AppMaintenanceWindowModel)
            .where(AppMaintenanceWindowModel.id == SINGLE_ROW_ID)
            .values(starts_at=starts_at, ends_at=ends_at, updated_by=staff_id, updated_at=now)
            .returning(AppMaintenanceWindowModel)
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise missing_single_row(AppMaintenanceWindowModel)
        return _record(row)
