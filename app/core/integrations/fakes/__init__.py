"""Logging stand-ins for the vendors; selectable only in `development` and `test` (CAP-13)."""

from app.core.integrations.fakes.email import LoggingEmailProvider
from app.core.integrations.fakes.geocoding import FakeGeocodingProvider
from app.core.integrations.fakes.push import LoggingPushProvider
from app.core.integrations.fakes.sms import LoggingSmsProvider

__all__ = [
    "FakeGeocodingProvider",
    "LoggingEmailProvider",
    "LoggingPushProvider",
    "LoggingSmsProvider",
]
