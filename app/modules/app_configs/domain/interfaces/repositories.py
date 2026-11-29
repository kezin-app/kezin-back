from collections.abc import Mapping
from datetime import date
from typing import Protocol

from app.modules.app_configs.domain.entities import (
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
