from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.common.responses.address import GeoPoint
from app.modules.app_configs.application.dto import AppConfigDto

# Contract schemas of app_configs.yaml (`app_configs_get_config`); class names match the
# component names.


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
