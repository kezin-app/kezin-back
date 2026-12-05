from collections.abc import Mapping
from datetime import date
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.common.pagination.schemas import SortingMethod
from app.common.pagination.sqlalchemy import SortColumns, apply_sorting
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

# `app_map_config` and `app_maintenance_window` hold one row each, with this id (seeded by the
# module migrations). Every reader and the admin repositories look the rows up through the two
# helpers below; a missing row is a defect and raises `LookupError`.
SINGLE_ROW_ID: Final = 1


def missing_single_row(model: type[AppMapConfigModel | AppMaintenanceWindowModel]) -> LookupError:
    return LookupError(f"{model.__tablename__} has no row")


async def map_config_row(session: AsyncSession, *, for_update: bool = False) -> AppMapConfigModel:
    """The single map row; `for_update` locks it until the transaction ends."""
    statement = select(AppMapConfigModel).where(AppMapConfigModel.id == SINGLE_ROW_ID)
    if for_update:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    row = await session.scalar(statement)
    if row is None:
        raise missing_single_row(AppMapConfigModel)
    return row


async def maintenance_window_row(
    session: AsyncSession, *, for_update: bool = False
) -> AppMaintenanceWindowModel:
    """The single maintenance row; `for_update` locks it until the transaction ends."""
    statement = select(AppMaintenanceWindowModel).where(
        AppMaintenanceWindowModel.id == SINGLE_ROW_ID
    )
    if for_update:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    row = await session.scalar(statement)
    if row is None:
        raise missing_single_row(AppMaintenanceWindowModel)
    return row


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
        row = await map_config_row(self._session)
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
        row = await maintenance_window_row(self._session)
        return MaintenanceWindowRecord(starts_at=row.starts_at, ends_at=row.ends_at)


async def read_admin_page(
    session: AsyncSession,
    statement: Select[Any],
    *,
    sort_columns: SortColumns,
    sort_key: str,
    sorting_method: SortingMethod,
    offset: int,
    limit: int,
) -> tuple[list[Any], int]:
    """One page of the single-entity `statement` and the total row count, read in one statement
    (`count(*) OVER ()` as an extra column) so a concurrent write cannot make them disagree.

    Only an empty page past the first row (`offset > 0`) runs a separate plain count, so the
    total of a page past the end is still right. Raises `InvalidSortKeyError` for a key outside
    `sort_columns`."""
    ordered = apply_sorting(
        statement.add_columns(func.count().over().label("total_items")),
        sort_key=sort_key,
        sorting_method=sorting_method,
        sort_columns=sort_columns,
    )
    rows = (await session.execute(ordered.offset(offset).limit(limit))).all()
    if rows:
        return [row[0] for row in rows], int(rows[0][1])
    if offset == 0:
        return [], 0
    total = await session.scalar(select(func.count()).select_from(statement.subquery()))
    return [], int(total or 0)
