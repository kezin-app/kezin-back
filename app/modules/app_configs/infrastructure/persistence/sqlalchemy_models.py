from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.clock import utc_now
from app.core.database import Base

_SEMVER_PATTERN = r"^[0-9]+\.[0-9]+\.[0-9]+$"


class AppVersionModel(Base):
    """Latest and minimum supported version per platform (app_configs.md §2.1)."""

    __tablename__ = "app_versions"
    __table_args__ = (
        CheckConstraint("platform IN ('ios', 'android', 'web')", name="platform"),
        CheckConstraint(f"latest_version ~ '{_SEMVER_PATTERN}'", name="latest_version"),
        CheckConstraint(f"minimum_version ~ '{_SEMVER_PATTERN}'", name="minimum_version"),
    )

    platform: Mapped[str] = mapped_column(String(8), primary_key=True)
    latest_version: Mapped[str] = mapped_column(String(20), nullable=False)
    minimum_version: Mapped[str] = mapped_column(String(20), nullable=False)
    store_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    updated_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class AppMapConfigModel(Base):
    """The single OpenStreetMap tile configuration row (app_configs.md §2.2)."""

    __tablename__ = "app_map_config"
    __table_args__ = (
        CheckConstraint("id = 1", name="single_row"),
        CheckConstraint("min_zoom BETWEEN 0 AND 22", name="min_zoom"),
        CheckConstraint("max_zoom BETWEEN 0 AND 22", name="max_zoom"),
        CheckConstraint("min_zoom <= max_zoom", name="zoom_order"),
    )

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, default=1, autoincrement=False)
    tile_url_template: Mapped[str] = mapped_column(String(500), nullable=False)
    attribution_text: Mapped[str] = mapped_column(String(200), nullable=False)
    attribution_url: Mapped[str] = mapped_column(String(500), nullable=False)
    min_zoom: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    max_zoom: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    default_center_lat: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    default_center_lng: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    updated_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class AppParameterModel(Base):
    """A tunable parameter read by other modules (app_configs.md §2.3)."""

    __tablename__ = "app_parameters"
    __table_args__ = (
        CheckConstraint("value_type IN ('bool', 'int')", name="value_type"),
        CheckConstraint(
            "(value_type = 'bool' AND bool_value IS NOT NULL AND int_value IS NULL) OR "
            "(value_type = 'int' AND int_value IS NOT NULL AND bool_value IS NULL)",
            name="value_matches_type",
        ),
    )

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value_type: Mapped[str] = mapped_column(String(4), nullable=False)
    bool_value: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    int_value: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    updated_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class AppWorkingCalendarModel(Base):
    """A day that overrides the Monday-Friday default (app_configs.md §2.4)."""

    __tablename__ = "app_working_calendar"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    is_working_day: Mapped[bool] = mapped_column(Boolean, nullable=False)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    updated_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class AppMaintenanceWindowModel(Base):
    """The single planned maintenance window (contract amendment CA-1)."""

    __tablename__ = "app_maintenance_window"
    __table_args__ = (
        CheckConstraint("id = 1", name="single_row"),
        CheckConstraint(
            "(starts_at IS NULL AND ends_at IS NULL) OR "
            "(starts_at IS NOT NULL AND ends_at IS NOT NULL AND starts_at < ends_at)",
            name="window_bounds",
        ),
    )

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, default=1, autoincrement=False)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
