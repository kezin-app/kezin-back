"""Vendor implementations for SMS, push and geocoding (CAP-13).

Settings validate the `*_PROVIDER` names and refuse a fake outside `development` and `test`
(`app/core/config.py`); this module only resolves a validated name to its implementation.
"""

from collections.abc import Callable, Mapping

from app.common.integrations.geocoding import GeocodingProvider
from app.common.integrations.push import PushProvider
from app.common.integrations.sms import SmsProvider
from app.core.config import FAKE_PROVIDER
from app.core.integrations.fakes import (
    FakeGeocodingProvider,
    LoggingPushProvider,
    LoggingSmsProvider,
)

_SMS_PROVIDERS: Mapping[str, Callable[[], SmsProvider]] = {FAKE_PROVIDER: LoggingSmsProvider}
_PUSH_PROVIDERS: Mapping[str, Callable[[], PushProvider]] = {FAKE_PROVIDER: LoggingPushProvider}
_GEOCODING_PROVIDERS: Mapping[str, Callable[[], GeocodingProvider]] = {
    FAKE_PROVIDER: FakeGeocodingProvider,
}


def build_sms_provider(name: str) -> SmsProvider:
    return _SMS_PROVIDERS[name]()


def build_push_provider(name: str) -> PushProvider:
    return _PUSH_PROVIDERS[name]()


def build_geocoding_provider(name: str) -> GeocodingProvider:
    return _GEOCODING_PROVIDERS[name]()
