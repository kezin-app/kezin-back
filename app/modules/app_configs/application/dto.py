from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from app.common.client_limits import ClientLimits
from app.common.pagination.schemas import PaginationMeta
from app.modules.app_configs.domain.entities import (
    AdminAppParameterRecord,
    AdminAppVersionRecord,
    AdminCalendarDayRecord,
    AppVersionRecord,
    MapConfigRecord,
)
from app.modules.app_configs.domain.rules.maintenance_window import VisibleMaintenance
from app.modules.app_configs.domain.rules.version_gate import UpdateState


@dataclass(frozen=True)
class VersionGateDto:
    version: AppVersionRecord
    update: UpdateState


@dataclass(frozen=True)
class AppConfigDto:
    version_gate: VersionGateDto | None
    map: MapConfigRecord
    limits: ClientLimits
    maintenance: VisibleMaintenance | None
    fetched_at: datetime


@dataclass(frozen=True)
class AdminAppVersionPageDto:
    items: tuple[AdminAppVersionRecord, ...]
    pagination: PaginationMeta


@dataclass(frozen=True)
class UpdateAppVersionCommand:
    """The validated body of `admin_app_configs_update_version`."""

    latest_version: str
    minimum_version: str
    store_url: str | None


@dataclass(frozen=True)
class UpdateMapConfigCommand:
    """The validated body of `admin_app_configs_update_map_config` (zoom range and order already
    checked by the schema)."""

    tile_url_template: str
    attribution_text: str
    attribution_url: str
    min_zoom: int
    max_zoom: int
    default_center_lat: Decimal
    default_center_lng: Decimal


@dataclass(frozen=True)
class AdminAppParameterPageDto:
    items: tuple[AdminAppParameterRecord, ...]
    pagination: PaginationMeta


@dataclass(frozen=True)
class UpdateAppParameterCommand:
    """The validated body of `admin_app_configs_update_parameter` (strict types, `int_value`
    within the 32-bit column); whether it matches the stored type is the use case's rule."""

    bool_value: bool | None
    int_value: int | None
    reason: str


@dataclass(frozen=True)
class CalendarDayFilter:
    """The inclusive `from` / `to` bounds of `admin_app_configs_list_calendar_days`; `None` is
    an open bound. `first` after `last` matches no row."""

    first: date | None = None
    last: date | None = None


@dataclass(frozen=True)
class AdminCalendarDayPageDto:
    items: tuple[AdminCalendarDayRecord, ...]
    pagination: PaginationMeta


@dataclass(frozen=True)
class UpdateCalendarDayCommand:
    """The validated body of `admin_app_configs_update_calendar_day`."""

    is_working_day: bool
    note: str | None


@dataclass(frozen=True)
class UpdateMaintenanceWindowCommand:
    """The validated body of `admin_app_configs_update_maintenance` (times carry an offset);
    the window rule is the use case's."""

    starts_at: datetime | None
    ends_at: datetime | None
    reason: str
