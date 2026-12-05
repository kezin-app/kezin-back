"""Title and body of a staff alert for `Accept-Language` (BRQ-13 A2, A13, A14, A17; BRQ-14 R1).

Params are ids and counts only (BRQ-13 R7, R14); a body never holds a phone number.
"""

from collections.abc import Mapping
from typing import Final

from app.common.localization.service import normalize_locale, translate_in
from app.modules.notifications.application.texts._babel_format import (
    format_count,
    format_date_time,
    plural_category,
)
from app.modules.notifications.application.texts.notification_message_text import (
    NotificationTextError,
)
from app.modules.notifications.domain.entities import NotificationText
from app.modules.notifications.domain.enums import StaffAlertType
from app.modules.notifications.domain.rules.params import DATETIME_KEYS, USER_COUNT

PREFIX: Final = "notifications_staff_"
PLURAL_CATEGORIES: Final = ("one", "few", "many", "other")
PLURAL_ALERT_TYPES: Final = frozenset({StaffAlertType.DAILY_USERS_THRESHOLD})


def staff_alert_message_text(
    alert_type: StaffAlertType, params: Mapping[str, str], language: str
) -> NotificationText:
    locale = normalize_locale(language)
    values = {key: _display_value(key, value, locale) for key, value in params.items()}
    base = f"{PREFIX}{alert_type}"
    body_key = f"{base}_body"
    if alert_type in PLURAL_ALERT_TYPES:
        body_key = f"{body_key}_{plural_category(_required(params, USER_COUNT), locale)}"
    return NotificationText(
        title=_fill(translate_in(locale, f"{base}_title"), values),
        message=_fill(translate_in(locale, body_key), values),
    )


def staff_alert_text_keys() -> frozenset[str]:
    keys: set[str] = set()
    for alert_type in StaffAlertType:
        base = f"{PREFIX}{alert_type}"
        keys.add(f"{base}_title")
        if alert_type in PLURAL_ALERT_TYPES:
            keys.update(f"{base}_body_{category}" for category in PLURAL_CATEGORIES)
        else:
            keys.add(f"{base}_body")
    return frozenset(keys)


def _display_value(key: str, value: str, locale: str) -> str:
    if key in DATETIME_KEYS:
        return format_date_time(value, locale)
    if key == USER_COUNT:
        return format_count(value, locale)
    return value


def _required(params: Mapping[str, str], key: str) -> str:
    value = params.get(key)
    if value is None:
        raise NotificationTextError(f"param {key!r} is required")
    return value


def _fill(template: str, values: Mapping[str, str]) -> str:
    try:
        return template.format_map(values)
    except (KeyError, IndexError, ValueError) as error:
        raise NotificationTextError(f"text {template!r} misses a param: {error}") from error
