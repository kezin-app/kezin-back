from collections.abc import Sequence

from app.modules.notifications.application.dto import SettingsDto
from app.modules.notifications.domain.entities import SettingSwitch
from app.modules.notifications.domain.rules.settings import setting_rows


def to_settings_dto(switches: Sequence[SettingSwitch]) -> SettingsDto:
    """The settings screen from the user's stored switches: `updated_at` is the latest change,
    None when the user never changed one."""
    return SettingsDto(
        items=setting_rows({switch.type: switch.enabled for switch in switches}),
        updated_at=max((switch.updated_at for switch in switches), default=None),
    )
