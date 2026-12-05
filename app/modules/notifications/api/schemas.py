from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.notifications.application.dto import SettingsDto
from app.modules.notifications.domain.entities import SettingRow, StoredPushToken
from app.modules.notifications.domain.enums import NotificationType, PushPermission, PushPlatform
from app.modules.notifications.domain.rules.push_tokens import MAX_TOKEN_LENGTH, MIN_TOKEN_LENGTH

# Contract schemas of notifications.yaml; class names match the component names.

# `NotificationServiceType`: N1-N15, the subjects of per-type settings.
NotificationServiceType = Literal[
    "join_request_received",
    "join_request_decided",
    "waitlist_promoted",
    "event_changed",
    "event_cancelled",
    "reminder_24h",
    "reminder_2h",
    "event_review_status",
    "chat_message",
    "case_update",
    "decision_applied",
    "event_invitation",
    "account_security",
    "data_export",
    "check_off_reminder",
]

Language = Literal["ru", "kk", "en"]


class NotificationSetting(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: NotificationServiceType
    enabled: bool
    can_disable: bool = Field(
        ..., description="False for N3, N4, N5, N8, N10, N11, N13, N14 (always enabled)."
    )

    @classmethod
    def from_row(cls, row: SettingRow) -> NotificationSetting:
        return cls.model_validate(
            {"type": row.type.value, "enabled": row.enabled, "can_disable": row.can_disable}
        )


class NotificationSettingsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[NotificationSetting] = Field(..., min_length=15, max_length=15)
    updated_at: datetime | None = Field(
        ..., description="Last change by the user; null while all defaults apply."
    )

    @classmethod
    def from_dto(cls, dto: SettingsDto) -> NotificationSettingsResponse:
        return cls(
            items=[NotificationSetting.from_row(row) for row in dto.items],
            updated_at=dto.updated_at,
        )


class NotificationSettingChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: NotificationServiceType
    enabled: bool

    @property
    def notification_type(self) -> NotificationType:
        return NotificationType(self.type)


class NotificationSettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    changes: list[NotificationSettingChange] = Field(
        ...,
        min_length=1,
        max_length=15,
        description=(
            "Switches to change. enabled false for a locked type → NOTIFICATION_TYPE_LOCKED; "
            "enabled true for a locked type is a no-op."
        ),
    )


class NotificationPushTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    token: str = Field(
        ...,
        min_length=MIN_TOKEN_LENGTH,
        max_length=MAX_TOKEN_LENGTH,
        description="FCM registration token (also used for iOS through FCM's APNs bridge).",
        repr=False,
    )
    platform: PushPlatform
    language: Language
    permission: PushPermission = Field(
        ..., description="OS notification permission at registration time."
    )


class NotificationPushTokenResponse(BaseModel):
    """The token itself is never returned."""

    model_config = ConfigDict(extra="forbid")

    platform: PushPlatform
    language: Language
    permission: PushPermission
    updated_at: datetime

    @classmethod
    def from_entity(cls, token: StoredPushToken) -> NotificationPushTokenResponse:
        return cls(
            platform=token.platform,
            language=token.language,
            permission=token.permission,
            updated_at=token.updated_at,
        )
