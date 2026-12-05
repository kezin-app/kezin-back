from collections.abc import Mapping
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from app.common.pagination.schemas import SortingMethod
from app.modules.app_configs.domain.entities import (
    AdminAppVersionRecord,
    AppVersionRecord,
    MaintenanceWindowRecord,
    MapConfigRecord,
)


class WorkingCalendarRepository(Protocol):
    async def list_overrides(self, first: date, last: date) -> Mapping[date, bool]: ...

    async def get_override(self, day: date) -> bool | None: ...


class AppParameterRepository(Protocol):
    async def get_value(self, key: str) -> tuple[str, bool | int] | None:
        """`(value_type, value)` of the parameter, `None` for an unknown key."""
        ...


class AppConfigRepository(Protocol):
    async def get_version(self, platform: str) -> AppVersionRecord | None: ...

    async def get_map_config(self) -> MapConfigRecord:
        """The single map row; a missing row is a defect (the seed guarantees it)."""
        ...

    async def get_maintenance_window(self) -> MaintenanceWindowRecord:
        """The single maintenance row; both times are `None` when no window is set."""
        ...


class AdminAppVersionRepository(Protocol):
    """The version rows for staff, on the request session; never commits."""

    async def list_page(
        self, *, sort_key: str, sorting_method: SortingMethod, offset: int, limit: int
    ) -> tuple[list[AdminAppVersionRecord], int]:
        """One page of version rows and the total count. Raises `InvalidSortKeyError` for a sort
        key other than `platform`."""
        ...

    async def lock_version(self, platform: str) -> AdminAppVersionRecord | None:
        """The platform's row, locked `FOR UPDATE` until the transaction ends."""
        ...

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
        """Write the row (`updated_by` = `staff_id`, `updated_at` = `now`) and return it."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
