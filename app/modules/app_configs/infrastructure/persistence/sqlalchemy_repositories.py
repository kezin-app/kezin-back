from collections.abc import Mapping
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.app_configs.domain.entities import (
    AppVersionRecord,
    MaintenanceWindowRecord,
    MapConfigRecord,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import (
    AppMaintenanceWindowModel,
    AppMapConfigModel,
    AppParameterModel,
    AppVersionModel,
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


class SqlAlchemyAppConfigRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_version(self, platform: str) -> AppVersionRecord | None:
        row = await self._session.get(AppVersionModel, platform)
        if row is None:
            return None
        return AppVersionRecord(
            platform=row.platform,
            latest_version=row.latest_version,
            minimum_version=row.minimum_version,
            store_url=row.store_url,
        )

    async def get_map_config(self) -> MapConfigRecord:
        row = await self._session.get(AppMapConfigModel, 1)
        if row is None:
            raise LookupError("app_map_config has no row")
        return MapConfigRecord(
            tile_url_template=row.tile_url_template,
            attribution_text=row.attribution_text,
            attribution_url=row.attribution_url,
            min_zoom=row.min_zoom,
            max_zoom=row.max_zoom,
            default_center_lat=row.default_center_lat,
            default_center_lng=row.default_center_lng,
        )

    async def get_maintenance_window(self) -> MaintenanceWindowRecord:
        row = await self._session.get(AppMaintenanceWindowModel, 1)
        if row is None:
            raise LookupError("app_maintenance_window has no row")
        return MaintenanceWindowRecord(starts_at=row.starts_at, ends_at=row.ends_at)
