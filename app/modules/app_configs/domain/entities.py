from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True)
class AppVersionRecord:
    platform: str
    latest_version: str
    minimum_version: str
    store_url: str | None


@dataclass(frozen=True)
class MaintenanceWindowRecord:
    starts_at: datetime | None
    ends_at: datetime | None


@dataclass(frozen=True)
class MapConfigRecord:
    tile_url_template: str
    attribution_text: str
    attribution_url: str
    min_zoom: int
    max_zoom: int
    default_center_lat: Decimal
    default_center_lng: Decimal


@dataclass(frozen=True)
class AdminAppVersionRecord:
    """A version row as staff see it (`AdminAppVersion`)."""

    platform: str
    latest_version: str
    minimum_version: str
    store_url: str | None
    updated_at: datetime


@dataclass(frozen=True)
class AdminMapConfigRecord:
    """The map row as staff see it (`AdminAppMapConfig`)."""

    tile_url_template: str
    attribution_text: str
    attribution_url: str
    min_zoom: int
    max_zoom: int
    default_center_lat: Decimal
    default_center_lng: Decimal
    updated_at: datetime


@dataclass(frozen=True)
class AdminAppParameterRecord:
    """A tunable parameter row as staff see it (`AdminAppParameter`). Exactly the column of
    `value_type` is set (check constraint `value_matches_type`)."""

    key: str
    value_type: str
    bool_value: bool | None
    int_value: int | None
    description: str
    updated_at: datetime


@dataclass(frozen=True)
class AdminCalendarDayRecord:
    """A working-calendar override row as staff see it (`AdminAppCalendarDay`)."""

    day: date
    is_working_day: bool
    note: str | None
    updated_at: datetime


@dataclass(frozen=True)
class AdminMaintenanceWindowRecord:
    """The maintenance row as staff see it (`AdminAppMaintenance`); both times are `None` when
    no window is set (CA-1)."""

    starts_at: datetime | None
    ends_at: datetime | None
    updated_at: datetime
