"""Per-type settings (BRQ-10 R1, R2, A2): every service type is on unless the user turned an
optional one off; locked types are always on."""

from collections.abc import Iterable, Mapping

from app.modules.notifications.domain.entities import SettingChange, SettingRow
from app.modules.notifications.domain.enums import NotificationType
from app.modules.notifications.domain.exceptions import NotificationTypeLockedError
from app.modules.notifications.domain.rules.catalog import (
    LOCKED_TYPES,
    OPTIONAL_TYPES,
    SERVICE_TYPES,
)


def setting_rows(switches: Mapping[NotificationType, bool]) -> list[SettingRow]:
    """The 15 rows N1-N15 in order. A stored switch of a locked type (none can exist: the table
    CHECK refuses it) would still read as on."""
    return [
        SettingRow(
            type=notification_type,
            enabled=switches.get(notification_type, True) or notification_type in LOCKED_TYPES,
            can_disable=notification_type in OPTIONAL_TYPES,
        )
        for notification_type in SERVICE_TYPES
    ]


def switches_to_store(changes: Iterable[SettingChange]) -> dict[NotificationType, bool]:
    """The optional-type switches a change list sets, the last change of a type winning.

    Turning a locked type off raises NOTIFICATION_TYPE_LOCKED before anything is stored;
    turning it on is a no-op (notifications.yaml `NotificationSettingsUpdateRequest`)."""
    switches: dict[NotificationType, bool] = {}
    for change in changes:
        if change.type in LOCKED_TYPES:
            if not change.enabled:
                raise NotificationTypeLockedError(change.type)
            continue
        if change.type in OPTIONAL_TYPES:
            switches[change.type] = change.enabled
    return switches
