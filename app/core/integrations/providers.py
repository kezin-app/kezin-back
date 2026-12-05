"""Vendor implementations for SMS, push and geocoding (CAP-13).

Settings validate the `*_PROVIDER` names and refuse a fake outside `development` and `test`
(`app/core/config.py`); this module only resolves a validated name to its implementation.
"""

from collections.abc import Callable, Mapping

from app.common.integrations.email import EmailProvider
from app.common.integrations.geocoding import GeocodingProvider
from app.common.integrations.push import PushProvider
from app.common.integrations.sms import SmsProvider
from app.core.config import (
    DEFAULT_MAPTILER_BASE_URL,
    FAKE_PROVIDER,
    FCM_PROVIDER,
    MAPTILER_PROVIDER,
)
from app.core.integrations.fakes import (
    FakeGeocodingProvider,
    LoggingEmailProvider,
    LoggingPushProvider,
    LoggingSmsProvider,
)
from app.modules.geo.infrastructure.integrations.maptiler_geocoding_provider import (
    MapTilerGeocodingProvider,
)

_SMS_PROVIDERS: Mapping[str, Callable[[], SmsProvider]] = {FAKE_PROVIDER: LoggingSmsProvider}
_EMAIL_PROVIDERS: Mapping[str, Callable[[], EmailProvider]] = {FAKE_PROVIDER: LoggingEmailProvider}
_PUSH_PROVIDERS: Mapping[str, Callable[[], PushProvider]] = {FAKE_PROVIDER: LoggingPushProvider}


def build_sms_provider(name: str) -> SmsProvider:
    return _SMS_PROVIDERS[name]()


def build_push_provider(
    name: str,
    *,
    fcm_credentials_file: str = "",
    fcm_project_id: str = "",
    fcm_http_timeout_seconds: float = 10.0,
) -> PushProvider:
    """`fcm_*` apply to `fcm` only. firebase-admin is imported here, on first use, so a process
    that never builds the FCM adapter (the API) never loads it (D-E20-1)."""
    if name == FCM_PROVIDER:
        from app.core.integrations.fcm_push_provider import FcmPushProvider, FcmSettings

        return FcmPushProvider(
            FcmSettings(
                credentials_file=fcm_credentials_file,
                project_id=fcm_project_id,
                http_timeout_seconds=fcm_http_timeout_seconds,
            )
        )
    return _PUSH_PROVIDERS[name]()


def build_email_provider(name: str) -> EmailProvider:
    return _EMAIL_PROVIDERS[name]()


def build_geocoding_provider(
    name: str,
    *,
    maptiler_api_key: str = "",
    maptiler_base_url: str = DEFAULT_MAPTILER_BASE_URL,
) -> GeocodingProvider:
    """`maptiler_*` apply to `maptiler` only; settings checked the key at startup."""
    if name == MAPTILER_PROVIDER:
        return MapTilerGeocodingProvider(api_key=maptiler_api_key, base_url=maptiler_base_url)
    return {FAKE_PROVIDER: FakeGeocodingProvider}[name]()
