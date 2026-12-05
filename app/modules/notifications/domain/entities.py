from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from app.modules.notifications.domain.enums import NotificationType, PushPermission, PushPlatform

# Device interface language stored with a push token; push texts use it (BRQ-10 R5, AC5).
DeviceLanguage = Literal["ru", "kk", "en"]


@dataclass(frozen=True, slots=True)
class SettingSwitch:
    """A switch the user changed (`notification_settings`). A type with no switch is on (R2)."""

    type: NotificationType
    enabled: bool
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class SettingRow:
    """One row of the settings screen: every service type, its state and whether it can be off."""

    type: NotificationType
    enabled: bool
    can_disable: bool


@dataclass(frozen=True, slots=True)
class SettingChange:
    type: NotificationType
    enabled: bool


@dataclass(frozen=True, slots=True)
class PushTokenRegistration:
    """What a device registers. `token` is the plaintext FCM token: it is only encrypted and
    hashed, never stored, returned or logged as is."""

    user_id: UUID
    session_id: UUID
    token: str
    platform: PushPlatform
    language: DeviceLanguage
    permission: PushPermission

    def __repr__(self) -> str:
        return (
            f"PushTokenRegistration(user_id={self.user_id}, session_id={self.session_id}, "
            f"platform={self.platform}, language={self.language}, permission={self.permission})"
        )


@dataclass(frozen=True, slots=True)
class StoredPushToken:
    """A stored device token without its value (`notification_push_tokens`)."""

    id: UUID
    user_id: UUID
    session_id: UUID
    platform: PushPlatform
    language: DeviceLanguage
    permission: PushPermission
    created_at: datetime
    updated_at: datetime
