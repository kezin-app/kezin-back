"""Babel formatting of dates, times, numbers and plurals for notification texts (BRQ-14 R2).

Times are shown in Asia/Almaty (UTC+5, no DST) through `zoneinfo`, never a fixed offset.
"""

from datetime import datetime
from typing import Final
from zoneinfo import ZoneInfo

from babel import Locale
from babel.dates import format_datetime
from babel.numbers import format_decimal

from app.common.localization.service import normalize_locale

ALMATY: Final = ZoneInfo("Asia/Almaty")
_DATE_TIME_PATTERN: Final = "d MMMM, HH:mm"
_TIME_PATTERN: Final = "HH:mm"


def format_date_time(value: str, language: str) -> str:
    return format_datetime(
        _parse(value), _DATE_TIME_PATTERN, tzinfo=ALMATY, locale=normalize_locale(language)
    )


def format_time(value: str, language: str) -> str:
    return format_datetime(
        _parse(value), _TIME_PATTERN, tzinfo=ALMATY, locale=normalize_locale(language)
    )


def format_count(value: str, language: str) -> str:
    return format_decimal(int(value), locale=normalize_locale(language))


def plural_category(value: str, language: str) -> str:
    """CLDR plural category (`one`, `few`, `many`, `other`) of a count in the language."""
    return str(Locale.parse(normalize_locale(language)).plural_form(int(value)))


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value)
