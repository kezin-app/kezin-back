from __future__ import annotations

from datetime import datetime
from typing import Literal, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.pagination.schemas import PaginationMeta
from app.modules.notifications.application.dto import (
    CenterItemDto,
    CenterPageDto,
    SettingsDto,
    StaffAlertDto,
    StaffAlertPageDto,
)
from app.modules.notifications.domain.entities import (
    SettingRow,
    StoredPushToken,
    StoredStaffPushToken,
)
from app.modules.notifications.domain.enums import (
    NotificationTargetType,
    NotificationType,
    PushPermission,
    PushPlatform,
)
from app.modules.notifications.domain.rules.params import EVENT_TITLE_MAX_LENGTH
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


class NotificationTarget(BaseModel):
    """Deep-link target: only the ids the target type needs are set, the others are null."""

    model_config = ConfigDict(extra="forbid")

    type: NotificationTargetType
    event_id: UUID | None
    chat_id: UUID | None
    request_id: UUID | None
    decision_id: UUID | None


class NotificationItem(BaseModel):
    """One item of the Notifications tab (BRQ-10 S3, R4, R6)."""

    model_config = ConfigDict(extra="forbid")

    notification_id: UUID
    type: NotificationType
    title: str
    message: str
    event_title: str | None = Field(..., max_length=EVENT_TITLE_MAX_LENGTH)
    target: NotificationTarget
    created_at: datetime
    is_read: bool
    counts_in_badge: bool = Field(..., description="False for chat_message items (R6, AC17).")

    @classmethod
    def from_dto(cls, dto: CenterItemDto) -> NotificationItem:
        item = dto.item
        target = item.target
        return cls(
            notification_id=item.id,
            type=item.type,
            title=dto.text.title,
            message=dto.text.message,
            event_title=item.event_title,
            target=NotificationTarget(
                type=target.type,
                event_id=target.event_id,
                chat_id=target.chat_id,
                request_id=target.request_id,
                decision_id=target.decision_id,
            ),
            created_at=item.created_at,
            is_read=item.is_read,
            counts_in_badge=item.counts_in_badge,
        )


class NotificationItemPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[NotificationItem]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: CenterPageDto) -> NotificationItemPageResponse:
        return cls(
            items=[NotificationItem.from_dto(item) for item in dto.items],
            pagination=dto.pagination,
        )


class NotificationUnreadCountResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unread_count: int = Field(
        ..., ge=0, description='Badge value without N9 items; displayed as "99+" above 99.'
    )


# Contract schemas of notifications.admin.yaml (story 20-13); class names match the components.

# `AdminStaffAlertType` (Decision D-A3).
AdminStaffAlertType = Literal[
    "case_deadline_80",
    "case_overdue",
    "emergency_admin_activity",
    "daily_users_threshold",
    "incident_registered",
    "incident_deadline_75",
    "incident_overdue",
    "deletion_due_soon",
    "staff_account_locked",
    "age_review_queued",
    "audit_chain_mismatch",
]
AdminStaffAlertObjectType = Literal[
    "case",
    "case_group",
    "incident",
    "user",
    "deletion",
    "staff_account",
    "audit_entry",
    "kz_user_count",
]


class AdminStaffAlert(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alert_id: UUID
    alert_type: AdminStaffAlertType
    title: str = Field(..., max_length=200, description="Localized for Accept-Language.")
    body: str = Field(..., max_length=2000, description="Localized; never contains a phone number.")
    object_type: AdminStaffAlertObjectType | None
    object_id: UUID | None
    created_at: datetime
    read_at: datetime | None

    @classmethod
    def from_dto(cls, dto: StaffAlertDto) -> AdminStaffAlert:
        item = dto.item
        return cls(
            alert_id=item.id,
            alert_type=item.alert_type.value,
            title=dto.text.title,
            body=dto.text.message,
            object_type=cast(AdminStaffAlertObjectType | None, item.object_type),
            object_id=item.object_id,
            created_at=item.created_at,
            read_at=item.read_at,
        )


class AdminStaffAlertPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminStaffAlert]
    unread_count: int = Field(..., ge=0)
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: StaffAlertPageDto) -> AdminStaffAlertPageResponse:
        return cls(
            items=[AdminStaffAlert.from_dto(item) for item in dto.items],
            unread_count=dto.unread_count,
            pagination=dto.pagination,
        )


class AdminStaffPushTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    token: str = Field(
        ...,
        min_length=MIN_TOKEN_LENGTH,
        max_length=MAX_TOKEN_LENGTH,
        description="FCM web-push registration token of this browser (Firebase JS SDK `getToken`).",
        repr=False,
    )


class AdminStaffPushTokenResponse(BaseModel):
    """The token itself is never returned."""

    model_config = ConfigDict(extra="forbid")

    language: Language
    updated_at: datetime

    @classmethod
    def from_entity(cls, token: StoredStaffPushToken) -> AdminStaffPushTokenResponse:
        return cls(language=token.language, updated_at=token.updated_at)
