from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationInfo,
    field_validator,
)

from app.common.pagination.schemas import PaginationMeta
from app.common.responses.address import GeoPoint
from app.modules.app_configs.application.dto import (
    AdminAppParameterPageDto,
    AdminAppVersionPageDto,
    AdminCalendarDayPageDto,
    AppConfigDto,
    UpdateAppParameterCommand,
    UpdateAppVersionCommand,
    UpdateCalendarDayCommand,
    UpdateMaintenanceWindowCommand,
    UpdateMapConfigCommand,
)
from app.modules.app_configs.domain.entities import (
    AdminAppParameterRecord,
    AdminAppVersionRecord,
    AdminCalendarDayRecord,
    AdminMaintenanceWindowRecord,
    AdminMapConfigRecord,
)

# Contract schemas of app_configs.yaml (`app_configs_get_config`) and app_configs.admin.yaml;
# class names match the component names.


class ClientPlatform(StrEnum):
    IOS = "ios"
    ANDROID = "android"
    WEB = "web"


class AppUpdate(StrEnum):
    NONE = "none"
    OPTIONAL = "optional"
    MANDATORY = "mandatory"


class AppConfigVersionGate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: ClientPlatform
    latest_version: str = Field(..., pattern=r"^\d+\.\d+\.\d+$")
    minimum_version: str = Field(..., pattern=r"^\d+\.\d+\.\d+$")
    update: AppUpdate = Field(..., description="Trace BRQ-01 S9.2-S9.3, R15.")
    store_url: str | None = Field(
        ..., json_schema_extra={"format": "uri"}, description="Null on the web."
    )


class AppConfigMap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tile_url_template: str
    attribution_text: str
    attribution_url: str = Field(..., json_schema_extra={"format": "uri"})
    min_zoom: int = Field(..., ge=0, le=22)
    max_zoom: int = Field(..., ge=0, le=22)
    default_center: GeoPoint


class AppConfigLimits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    otp_code_length: int = Field(
        ..., json_schema_extra={"const": 6}, description="Trace BRQ-01 R7."
    )
    otp_code_ttl_seconds: int
    otp_resend_seconds: int
    pending_action_ttl_seconds: int
    minimum_age_years: int = Field(
        ...,
        json_schema_extra={"const": 18},
        description="Founder decision: 18+ only. Trace BRQ-01 R10.",
    )
    display_name_min_length: int
    display_name_max_length: int
    alt_text_max_length: int
    image_max_bytes: int
    report_evidence_max_bytes: int
    image_content_types: list[str]
    event_title_min_length: int
    event_title_max_length: int
    event_description_min_length: int
    event_description_max_length: int
    event_photos_max: int
    chat_message_max_length: int
    report_description_min_length: int
    report_description_max_length: int
    report_attachments_max: int
    appeal_window_days: int
    data_export_link_days: int


class AppConfigMaintenance(BaseModel):
    """Planned maintenance window. Times are instants; clients show Asia/Almaty."""

    model_config = ConfigDict(extra="forbid")

    starts_at: datetime
    ends_at: datetime
    is_active: bool = Field(..., description="True while starts_at <= now < ends_at.")


class AppConfigResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_gate: AppConfigVersionGate | None = Field(
        ..., description="Null when X-Client-Platform is missing."
    )
    map: AppConfigMap
    limits: AppConfigLimits
    maintenance: AppConfigMaintenance | None = Field(
        ...,
        description=(
            "The planned maintenance window, present from 24 hours before starts_at until "
            "ends_at, otherwise null."
        ),
    )
    fetched_at: datetime = Field(..., description="Server time of this response.")

    @classmethod
    def from_dto(cls, dto: AppConfigDto) -> AppConfigResponse:
        gate = dto.version_gate
        return cls(
            version_gate=None
            if gate is None
            else AppConfigVersionGate(
                platform=ClientPlatform(gate.version.platform),
                latest_version=gate.version.latest_version,
                minimum_version=gate.version.minimum_version,
                update=AppUpdate(gate.update.value),
                store_url=gate.version.store_url,
            ),
            map=AppConfigMap(
                tile_url_template=dto.map.tile_url_template,
                attribution_text=dto.map.attribution_text,
                attribution_url=dto.map.attribution_url,
                min_zoom=dto.map.min_zoom,
                max_zoom=dto.map.max_zoom,
                default_center=GeoPoint(
                    lat=float(dto.map.default_center_lat), lng=float(dto.map.default_center_lng)
                ),
            ),
            limits=AppConfigLimits(
                **{
                    **dto.limits.__dict__,
                    "image_content_types": list(dto.limits.image_content_types),
                }
            ),
            maintenance=None
            if dto.maintenance is None
            else AppConfigMaintenance(
                starts_at=dto.maintenance.starts_at,
                ends_at=dto.maintenance.ends_at,
                is_active=dto.maintenance.is_active,
            ),
            fetched_at=dto.fetched_at,
        )


# --- app_configs.admin.yaml ---------------------------------------------------------------------

# Request-only rules below are validators, not schema keywords, so the published schemas keep the
# contract text (`make contract-check`); each failure is `VALIDATION_FAILED`.


def _no_nul(value: str | None) -> str | None:
    """PostgreSQL text refuses `\\x00`; refused here instead of failing the insert with a 500."""
    if value is not None and "\x00" in value:
        raise ValueError("value must not contain the NUL character")
    return value


def _stripped(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


def _stripped_or_none(value: object) -> object:
    stripped = _stripped(value)
    return None if stripped == "" else stripped


# The audited reason: stripped before the length check, so 5-1000 characters hold after
# stripping and a whitespace-only reason is refused; the stored and audited value is the
# stripped one.
AdminReason = Annotated[
    str,
    Field(min_length=5, max_length=1000),
    BeforeValidator(_stripped),
    AfterValidator(_no_nul),
]

# The contract pattern, published as written. In a request body two more checks run as a
# validator, so they do not change the published schema: ASCII digits only (the schema's `\d`
# also matches other scripts, which `parse_version` refuses), no leading zero in a part (`01.0.0`,
# `1.02.0`; a part that is `0` stays valid) and the `String(20)` column length. Each fails as
# `VALIDATION_FAILED`, not 500.
AdminAppSemver = Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+$")]
_MAX_VERSION_LENGTH = 20


def _storable_version(value: str) -> str:
    if len(value) > _MAX_VERSION_LENGTH or not value.isascii():
        raise ValueError("version must be ASCII major.minor.patch of at most 20 characters")
    if any(len(part) > 1 and part.startswith("0") for part in value.split(".")):
        raise ValueError("version parts must not have a leading zero")
    return value


AdminAppSemverInput = Annotated[AdminAppSemver, AfterValidator(_storable_version)]


def _absolute_https_url(value: str | None) -> str | None:
    """`store_url`: an absolute `https://` URL with a host; `http://` is refused."""
    if value is not None and urlsplit(value).scheme != "https":
        raise ValueError("value must be an absolute https URL")
    return _absolute_http_url(value)


def _absolute_http_url(value: str | None) -> str | None:
    """The contract's `format: uri`, which FastAPI does not enforce: an absolute http(s) URL."""
    if value is None:
        return None
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc or any(c.isspace() for c in value):
        raise ValueError("value must be an absolute http or https URL")
    return value


StoreUrl = Annotated[
    str | None,
    Field(max_length=500, json_schema_extra={"format": "uri"}),
    AfterValidator(_no_nul),
    AfterValidator(_absolute_https_url),
]


class AdminAppVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: ClientPlatform
    latest_version: AdminAppSemver
    minimum_version: AdminAppSemver
    store_url: str | None = Field(..., max_length=500, json_schema_extra={"format": "uri"})
    updated_at: datetime

    @classmethod
    def from_record(cls, record: AdminAppVersionRecord) -> AdminAppVersion:
        return cls(
            platform=ClientPlatform(record.platform),
            latest_version=record.latest_version,
            minimum_version=record.minimum_version,
            store_url=record.store_url,
            updated_at=record.updated_at,
        )


class AdminAppVersionPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminAppVersion]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: AdminAppVersionPageDto) -> AdminAppVersionPageResponse:
        return cls(
            items=[AdminAppVersion.from_record(item) for item in dto.items],
            pagination=dto.pagination,
        )


class AdminAppVersionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latest_version: AdminAppSemverInput
    minimum_version: AdminAppSemverInput
    store_url: StoreUrl

    def to_command(self) -> UpdateAppVersionCommand:
        return UpdateAppVersionCommand(
            latest_version=self.latest_version,
            minimum_version=self.minimum_version,
            store_url=self.store_url,
        )


# `format: uri` of `attribution_url`, checked like `store_url` (an absolute http(s) URL).
AttributionUrl = Annotated[
    str,
    Field(max_length=500, json_schema_extra={"format": "uri"}),
    AfterValidator(_no_nul),
    AfterValidator(_absolute_http_url),
]
Zoom = Annotated[int, Field(ge=0, le=22)]


class AdminAppMapConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tile_url_template: str = Field(..., max_length=500)
    attribution_text: str = Field(..., max_length=200)
    attribution_url: str = Field(..., max_length=500, json_schema_extra={"format": "uri"})
    min_zoom: Zoom
    max_zoom: Zoom
    default_center: GeoPoint
    updated_at: datetime

    @classmethod
    def from_record(cls, record: AdminMapConfigRecord) -> AdminAppMapConfig:
        return cls(
            tile_url_template=record.tile_url_template,
            attribution_text=record.attribution_text,
            attribution_url=record.attribution_url,
            min_zoom=record.min_zoom,
            max_zoom=record.max_zoom,
            default_center=GeoPoint(
                lat=float(record.default_center_lat), lng=float(record.default_center_lng)
            ),
            updated_at=record.updated_at,
        )


class AdminAppMapConfigUpdateRequest(BaseModel):
    """The tile URL and attribution rules are business rules of the use case (their own error
    codes); the zoom order is a schema rule, reported as `VALIDATION_FAILED` on `max_zoom`."""

    model_config = ConfigDict(extra="forbid")

    tile_url_template: Annotated[str, Field(max_length=500), AfterValidator(_no_nul)]
    attribution_text: Annotated[str, Field(max_length=200), AfterValidator(_no_nul)]
    attribution_url: AttributionUrl
    min_zoom: Zoom
    max_zoom: Zoom
    default_center: GeoPoint

    @field_validator("max_zoom")
    @classmethod
    def _max_zoom_not_below_min_zoom(cls, value: int, info: ValidationInfo) -> int:
        min_zoom = info.data.get("min_zoom")
        if min_zoom is not None and value < min_zoom:
            raise ValueError("max_zoom must not be below min_zoom")
        return value

    def to_command(self) -> UpdateMapConfigCommand:
        return UpdateMapConfigCommand(
            tile_url_template=self.tile_url_template,
            attribution_text=self.attribution_text,
            attribution_url=self.attribution_url,
            min_zoom=self.min_zoom,
            max_zoom=self.max_zoom,
            default_center_lat=Decimal(str(self.default_center.lat)),
            default_center_lng=Decimal(str(self.default_center.lng)),
        )


class ParameterValueType(StrEnum):
    BOOL = "bool"
    INT = "int"


class AdminAppParameter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(..., max_length=80)
    value_type: ParameterValueType
    bool_value: bool | None
    int_value: int | None
    description: str = Field(..., max_length=300)
    updated_at: datetime

    @classmethod
    def from_record(cls, record: AdminAppParameterRecord) -> AdminAppParameter:
        return cls(
            key=record.key,
            value_type=ParameterValueType(record.value_type),
            bool_value=record.bool_value,
            int_value=record.int_value,
            description=record.description,
            updated_at=record.updated_at,
        )


class AdminAppParameterPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminAppParameter]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: AdminAppParameterPageDto) -> AdminAppParameterPageResponse:
        return cls(
            items=[AdminAppParameter.from_record(item) for item in dto.items],
            pagination=dto.pagination,
        )


# The `Integer` column of `app_parameters.int_value`. Checked as a validator so the published
# schema keeps the contract text (`{type: [integer, 'null']}`); fails as `VALIDATION_FAILED`.
_INT32_MIN = -(2**31)
_INT32_MAX = 2**31 - 1


def _storable_int(value: int | None) -> int | None:
    if value is not None and not _INT32_MIN <= value <= _INT32_MAX:
        raise ValueError("int_value must fit a 32-bit signed integer")
    return value


def _integral_number(value: object) -> object:
    """An integral JSON number (`7.0`) is the integer it names; `7.5`, `true` and `"7"` reach
    the strict check unchanged and fail there."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


class AdminAppParameterUpdateRequest(BaseModel):
    """`bool_value` and `int_value` are strict (no `1` to `true` or `true` to `1` coercion).
    Whether the body sets exactly the column of the stored type is a rule of the use case
    (`APP_CONFIG_VALUE_TYPE_MISMATCH`)."""

    model_config = ConfigDict(extra="forbid")

    bool_value: StrictBool | None
    int_value: Annotated[
        StrictInt | None, BeforeValidator(_integral_number), AfterValidator(_storable_int)
    ]
    reason: AdminReason

    def to_command(self) -> UpdateAppParameterCommand:
        return UpdateAppParameterCommand(
            bool_value=self.bool_value, int_value=self.int_value, reason=self.reason
        )


class AdminAppCalendarDay(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: date
    is_working_day: bool
    note: str | None = Field(..., max_length=200)
    updated_at: datetime

    @classmethod
    def from_record(cls, record: AdminCalendarDayRecord) -> AdminAppCalendarDay:
        return cls(
            day=record.day,
            is_working_day=record.is_working_day,
            note=record.note,
            updated_at=record.updated_at,
        )


class AdminAppCalendarDayPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminAppCalendarDay]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: AdminCalendarDayPageDto) -> AdminAppCalendarDayPageResponse:
        return cls(
            items=[AdminAppCalendarDay.from_record(item) for item in dto.items],
            pagination=dto.pagination,
        )


class AdminAppCalendarDayUpdateRequest(BaseModel):
    """`is_working_day` is strict (no `1` or `"true"` coercion); `note` is required and may be
    null. The note is stored stripped, a blank note as null."""

    model_config = ConfigDict(extra="forbid")

    is_working_day: StrictBool
    note: Annotated[
        str | None,
        Field(max_length=200),
        BeforeValidator(_stripped_or_none),
        AfterValidator(_no_nul),
    ]

    def to_command(self) -> UpdateCalendarDayCommand:
        return UpdateCalendarDayCommand(is_working_day=self.is_working_day, note=self.note)


class AdminAppMaintenance(BaseModel):
    """Both times are null when no window is set (CA-1); returned in UTC."""

    model_config = ConfigDict(extra="forbid")

    starts_at: datetime | None
    ends_at: datetime | None
    updated_at: datetime

    @classmethod
    def from_record(cls, record: AdminMaintenanceWindowRecord) -> AdminAppMaintenance:
        return cls(starts_at=record.starts_at, ends_at=record.ends_at, updated_at=record.updated_at)


def _utc_representable(value: datetime | None) -> datetime | None:
    """A time whose UTC conversion leaves the `datetime` range (year 9999 with a negative
    offset, year 1 with a positive one) is `VALIDATION_FAILED`, not a 500."""
    if value is not None:
        try:
            value.astimezone(UTC)
        except OverflowError as error:
            raise ValueError("time must be representable in UTC") from error
    return value


MaintenanceTime = Annotated[AwareDatetime | None, AfterValidator(_utc_representable)]


class AdminAppMaintenanceUpdateRequest(BaseModel):
    """Times must carry an offset (a naive time is `VALIDATION_FAILED`). Both null clears the
    window; the window rule is the use case's (`APP_CONFIG_MAINTENANCE_WINDOW_INVALID`)."""

    model_config = ConfigDict(extra="forbid")

    starts_at: MaintenanceTime
    ends_at: MaintenanceTime
    reason: AdminReason

    def to_command(self) -> UpdateMaintenanceWindowCommand:
        return UpdateMaintenanceWindowCommand(
            starts_at=self.starts_at, ends_at=self.ends_at, reason=self.reason
        )
