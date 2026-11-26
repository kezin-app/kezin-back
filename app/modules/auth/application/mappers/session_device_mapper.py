"""Template device fields -> `auth_sessions` device columns (removed with the template, story 9).

The template login sends `os`, `model` and `app_version`: `os` becomes the platform when it is
`ios`, `android` or `web` (else `web`), and `model` becomes the device label shown in the
sessions list. No install or hardware identifier is stored (BRQ-14 R10).
"""

from collections.abc import Mapping
from typing import Literal

from app.common.contracts.sessions import SessionDevice
from app.modules.auth.domain.entities import DeviceInfo, LoginRequest

Platform = Literal["ios", "android", "web"]
_PLATFORMS: Mapping[str, Platform] = {"ios": "ios", "android": "android", "web": "web"}

DEVICE_LABEL_MAX_LENGTH = 128
APP_VERSION_MAX_LENGTH = 32


def _bounded(value: str, max_length: int) -> str | None:
    text = value.strip()
    return text[:max_length] if text else None


def template_platform(os_name: str) -> Platform:
    return _PLATFORMS.get(os_name.strip().lower(), "web")


def template_device_label(device: DeviceInfo) -> str | None:
    return _bounded(device.model, DEVICE_LABEL_MAX_LENGTH)


def template_app_version(device: DeviceInfo) -> str | None:
    return _bounded(device.app_version, APP_VERSION_MAX_LENGTH)


def session_device(login_request: LoginRequest) -> SessionDevice:
    return SessionDevice(
        platform=template_platform(login_request.platform),
        device_label=login_request.device_label,
        app_version=login_request.app_version,
    )
