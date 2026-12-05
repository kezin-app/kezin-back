from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.app_configs.domain.entities import AdminMaintenanceWindowRecord
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import (
    AppMaintenanceWindowModel,
)

_WINDOW_ROW_ID = 1


def _record(row: AppMaintenanceWindowModel) -> AdminMaintenanceWindowRecord:
    return AdminMaintenanceWindowRecord(
        starts_at=row.starts_at, ends_at=row.ends_at, updated_at=row.updated_at
    )


def _missing() -> LookupError:
    return LookupError("app_maintenance_window has no row")


class SqlAlchemyAdminMaintenanceWindowRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self) -> AdminMaintenanceWindowRecord:
        row = await self._session.scalar(
            select(AppMaintenanceWindowModel).where(AppMaintenanceWindowModel.id == _WINDOW_ROW_ID)
        )
        if row is None:
            raise _missing()
        return _record(row)

    async def lock(self) -> AdminMaintenanceWindowRecord:
        row = await self._session.scalar(
            select(AppMaintenanceWindowModel)
            .where(AppMaintenanceWindowModel.id == _WINDOW_ROW_ID)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise _missing()
        return _record(row)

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
            .where(AppMaintenanceWindowModel.id == _WINDOW_ROW_ID)
            .values(starts_at=starts_at, ends_at=ends_at, updated_by=staff_id, updated_at=now)
            .returning(AppMaintenanceWindowModel)
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise _missing()
        return _record(row)
