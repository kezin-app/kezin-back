from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from app.common.pagination.schemas import SortingMethod
from app.modules.app_configs.domain.entities import (
    AdminAppParameterRecord,
    AdminAppVersionRecord,
    AdminCalendarDayRecord,
    AdminMaintenanceWindowRecord,
    AdminMapConfigRecord,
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

    async def lock_version(self, platform: str) -> AdminAppVersionRecord:
        """The platform's row, locked `FOR UPDATE` until the transaction ends. A missing row is a
        defect (the seed guarantees the three rows) and raises `LookupError`."""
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


class AdminMapConfigRepository(Protocol):
    """The single map row for staff, on the request session; never commits. A missing row is a
    defect (the seed guarantees it) and raises `LookupError`."""

    async def get(self) -> AdminMapConfigRecord: ...

    async def lock(self) -> AdminMapConfigRecord:
        """The row, locked `FOR UPDATE` until the transaction ends."""
        ...

    async def update(
        self,
        *,
        tile_url_template: str,
        attribution_text: str,
        attribution_url: str,
        min_zoom: int,
        max_zoom: int,
        default_center_lat: Decimal,
        default_center_lng: Decimal,
        staff_id: UUID,
        now: datetime,
    ) -> AdminMapConfigRecord:
        """Write the row (`updated_by` = `staff_id`, `updated_at` = `now`) and return it as
        stored (the centre rounded to 6 decimals)."""
        ...


class AdminAppParameterRepository(Protocol):
    """The tunable parameter rows for staff, on the request session; never commits. Keys,
    `value_type` and `description` come from module migrations and are never written here."""

    async def list_page(
        self, *, sort_key: str, sorting_method: SortingMethod, offset: int, limit: int
    ) -> tuple[list[AdminAppParameterRecord], int]:
        """One page of parameter rows and the total count. Raises `InvalidSortKeyError` for a
        sort key other than `key`."""
        ...

    async def lock(self, key: str) -> AdminAppParameterRecord | None:
        """The parameter's row, locked `FOR UPDATE` until the transaction ends; `None` for an
        unknown key."""
        ...

    async def update(
        self,
        key: str,
        *,
        bool_value: bool | None,
        int_value: int | None,
        staff_id: UUID,
        now: datetime,
    ) -> AdminAppParameterRecord:
        """Write the value (`updated_by` = `staff_id`, `updated_at` = `now`) and return the row."""
        ...


class AdminCalendarDayRepository(Protocol):
    """The working-calendar override rows for staff, on the request session; never commits."""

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
        """One page of the rows with `first <= day <= last` (a `None` bound is open) and their
        total count. Raises `InvalidSortKeyError` for a sort key other than `day`."""
        ...

    async def lock(self, day: date) -> AdminCalendarDayRecord | None:
        """The day's row, locked `FOR UPDATE` until the transaction ends; `None` when the day has
        no row. The day itself is locked too (a transaction-scoped advisory lock taken first), so
        two transactions writing the same day, its first insert included, run one after the
        other."""
        ...

    async def upsert(
        self,
        day: date,
        *,
        is_working_day: bool,
        note: str | None,
        staff_id: UUID,
        now: datetime,
    ) -> AdminCalendarDayRecord:
        """Insert the day's row or replace the existing one (`ON CONFLICT (day) DO UPDATE`),
        with `updated_by` = `staff_id` and `updated_at` = `now`, and return it as stored."""
        ...


class AdminMaintenanceWindowRepository(Protocol):
    """The single maintenance row for staff, on the request session; never commits. A missing
    row is a defect (the seed guarantees it) and raises `LookupError`."""

    async def get(self) -> AdminMaintenanceWindowRecord: ...

    async def lock(self) -> AdminMaintenanceWindowRecord:
        """The row, locked `FOR UPDATE` until the transaction ends."""
        ...

    async def update(
        self,
        *,
        starts_at: datetime | None,
        ends_at: datetime | None,
        staff_id: UUID,
        now: datetime,
    ) -> AdminMaintenanceWindowRecord:
        """Write the window (`updated_by` = `staff_id`, `updated_at` = `now`) and return it."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
