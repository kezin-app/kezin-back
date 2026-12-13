"""Title and message of a notification in one language (BRQ-10 S1 step 2, R4, R5; BRQ-14 R1, R2).

Texts are never stored: the center renders them for `Accept-Language`, a push for the device
language. Keys live in the shared catalogs with the prefix `notifications_`; event titles, place
names and chat previews are user content and are inserted as written, never translated.
"""

from collections.abc import Callable, Mapping
from typing import Final

from app.common.localization.service import DEFAULT_LOCALE, normalize_locale, translate_in
from app.modules.notifications.application.texts._babel_format import (
    format_date_time,
    format_time,
)
from app.modules.notifications.domain.entities import NotificationText
from app.modules.notifications.domain.enums import NotificationType, NotificationVariant
from app.modules.notifications.domain.rules.catalog import ALLOWED_VARIANTS, is_allowed_variant
from app.modules.notifications.domain.rules.params import (
    APPEAL_UNTIL,
    CHANGE_KEYS,
    DATETIME_KEYS,
    ENDS_AT,
    INCIDENT_TEXTS,
    MEETING_POINT,
    NEW,
    OLD,
    PLACE_NAME,
    PLATFORM,
    PREVIEW,
    RULE_CODE,
    START_AT,
    NotificationParams,
    ParamValue,
)

T = NotificationType
V = NotificationVariant

PREFIX: Final = "notifications_"
MISSING_VALUE: Final = "—"
CHANGE_SEPARATOR: Final = "; "
PLATFORM_NAMES: Final = {"ios": "iOS", "android": "Android", "web": "Web"}

RULE_SUFFIX_KEY: Final = "notifications_rule_suffix"
ENDS_AT_SUFFIX_KEY: Final = "notifications_ends_at_suffix"
APPEAL_UNTIL_SUFFIX_KEY: Final = "notifications_appeal_until_suffix"
EVENT_CHANGED_GENERIC_KEY: Final = "notifications_event_changed_message_generic"
EVENT_CHANGED_FIELD_KEYS: Final = {
    START_AT: "notifications_event_changed_start",
    "end_at": "notifications_event_changed_end",
    PLACE_NAME: "notifications_event_changed_place",
    MEETING_POINT: "notifications_event_changed_meeting_point",
}
REMINDER_2H_SEE_EVENT_KEY: Final = "notifications_reminder_2h_message_see_event"
NEW_SIGN_IN_PLATFORM_KEY: Final = "notifications_account_security_new_sign_in_message_platform"
CHAT_MESSAGE_NO_PREVIEW_KEY: Final = "notifications_chat_message_message_no_preview"


class NotificationTextError(ValueError):
    """A type, variant or param combination the catalog cannot render: a programming error."""


def notification_message_text(
    notification_type: NotificationType,
    variant: NotificationVariant | None,
    params: Mapping[str, ParamValue],
    language: str,
    *,
    member_location: str | None = None,
) -> NotificationText:
    """`member_location` is the Private Event address of an N7 center item, resolved at read
    time for a member only (Decision Q-NOTIFICATIONS-11); a push never passes it."""
    if not is_allowed_variant(notification_type, variant):
        raise NotificationTextError(f"{notification_type}: variant {variant!r} is not allowed")
    locale = normalize_locale(language)
    base = _base_key(notification_type, variant)
    title = _fill(translate_in(locale, f"{base}_title"), _display_values(params, locale))
    build_message = _MESSAGES.get(notification_type, _plain_message)
    message = build_message(base, dict(params), locale, member_location)
    return NotificationText(title=title, message=message)


def notification_text_keys() -> frozenset[str]:
    """Every catalog key the renderer can read, for the missing-key test (BRQ-14 A1)."""
    keys = {
        RULE_SUFFIX_KEY,
        ENDS_AT_SUFFIX_KEY,
        APPEAL_UNTIL_SUFFIX_KEY,
        EVENT_CHANGED_GENERIC_KEY,
        REMINDER_2H_SEE_EVENT_KEY,
        NEW_SIGN_IN_PLATFORM_KEY,
        CHAT_MESSAGE_NO_PREVIEW_KEY,
        *EVENT_CHANGED_FIELD_KEYS.values(),
    }
    for notification_type, variants in ALLOWED_VARIANTS.items():
        for variant in variants:
            base = _base_key(notification_type, variant)
            keys.add(f"{base}_title")
            if notification_type is not T.INCIDENT_NOTICE:
                keys.add(f"{base}_message")
    return frozenset(keys)


def _base_key(notification_type: NotificationType, variant: NotificationVariant | None) -> str:
    if variant is None:
        return f"{PREFIX}{notification_type}"
    return f"{PREFIX}{notification_type}_{variant}"


def _plain_message(
    base: str, params: NotificationParams, locale: str, member_location: str | None
) -> str:
    return _fill(translate_in(locale, f"{base}_message"), _display_values(params, locale))


def _event_changed_message(
    base: str, params: NotificationParams, locale: str, member_location: str | None
) -> str:
    old = _mapping(params.get(OLD))
    new = _mapping(params.get(NEW))
    changes = [
        _fill(
            translate_in(locale, EVENT_CHANGED_FIELD_KEYS[field]),
            {
                "old": _display_value(field, old.get(field), locale),
                "new": _display_value(field, new[field], locale),
            },
        )
        for field in CHANGE_KEYS
        if field in new
    ]
    values = _display_values(params, locale)
    if not changes:
        return _fill(translate_in(locale, EVENT_CHANGED_GENERIC_KEY), values)
    return _fill(
        translate_in(locale, f"{base}_message"),
        {**values, "changes": CHANGE_SEPARATOR.join(changes)},
    )


def _reminder_2h_message(
    base: str, params: NotificationParams, locale: str, member_location: str | None
) -> str:
    values = _display_values(params, locale)
    values["start_time"] = format_time(_text(params, START_AT), locale)
    location = _text_or_none(params, MEETING_POINT) or _text_or_none(params, PLACE_NAME)
    location = location or member_location
    if location is None:
        return _fill(translate_in(locale, REMINDER_2H_SEE_EVENT_KEY), values)
    return _fill(translate_in(locale, f"{base}_message"), {**values, "location": location})


def _review_status_message(
    base: str, params: NotificationParams, locale: str, member_location: str | None
) -> str:
    return _with_suffixes(_plain_message(base, params, locale, None), params, locale, (RULE_CODE,))


def _decision_message(
    base: str, params: NotificationParams, locale: str, member_location: str | None
) -> str:
    message = _plain_message(base, params, locale, None)
    if base.endswith((V.LIFTED, V.REVERSED)):
        return message
    return _with_suffixes(message, params, locale, (RULE_CODE, ENDS_AT, APPEAL_UNTIL))


def _account_security_message(
    base: str, params: NotificationParams, locale: str, member_location: str | None
) -> str:
    platform = _text_or_none(params, PLATFORM)
    if not base.endswith(V.NEW_SIGN_IN) or platform is None:
        return _plain_message(base, params, locale, None)
    return _fill(
        translate_in(locale, NEW_SIGN_IN_PLATFORM_KEY),
        {"platform": PLATFORM_NAMES.get(platform, platform)},
    )


def _chat_message(
    base: str, params: NotificationParams, locale: str, member_location: str | None
) -> str:
    if _text_or_none(params, PREVIEW) is None:
        return translate_in(locale, CHAT_MESSAGE_NO_PREVIEW_KEY)
    return _plain_message(base, params, locale, None)


def _incident_message(
    base: str, params: NotificationParams, locale: str, member_location: str | None
) -> str:
    texts = _mapping(params.get(INCIDENT_TEXTS))
    text = texts.get(locale) or texts.get(DEFAULT_LOCALE) or next(iter(texts.values()), None)
    if text is None:
        raise NotificationTextError("incident_notice needs incident_texts")
    return text


_SUFFIX_KEYS: Final = {
    RULE_CODE: RULE_SUFFIX_KEY,
    ENDS_AT: ENDS_AT_SUFFIX_KEY,
    APPEAL_UNTIL: APPEAL_UNTIL_SUFFIX_KEY,
}

type _MessageBuilder = Callable[[str, NotificationParams, str, str | None], str]

_MESSAGES: Final[Mapping[NotificationType, _MessageBuilder]] = {
    T.EVENT_CHANGED: _event_changed_message,
    T.REMINDER_2H: _reminder_2h_message,
    T.EVENT_REVIEW_STATUS: _review_status_message,
    T.DECISION_APPLIED: _decision_message,
    T.ACCOUNT_SECURITY: _account_security_message,
    T.CHAT_MESSAGE: _chat_message,
    T.INCIDENT_NOTICE: _incident_message,
}


def _with_suffixes(
    message: str, params: NotificationParams, locale: str, keys: tuple[str, ...]
) -> str:
    values = _display_values(params, locale)
    parts = [message]
    parts.extend(
        _fill(translate_in(locale, _SUFFIX_KEYS[key]), values) for key in keys if key in params
    )
    return " ".join(parts)


def _display_values(params: Mapping[str, ParamValue], locale: str) -> dict[str, str]:
    return {
        key: _display_value(key, value, locale)
        for key, value in params.items()
        if isinstance(value, str)
    }


def _display_value(key: str, value: str | None, locale: str) -> str:
    if not value:
        return MISSING_VALUE
    if key in DATETIME_KEYS:
        return format_date_time(value, locale)
    return value


def _fill(template: str, values: Mapping[str, str]) -> str:
    try:
        return template.format_map(values)
    except (KeyError, IndexError, ValueError) as error:
        raise NotificationTextError(f"text {template!r} misses a param: {error}") from error


def _mapping(value: ParamValue | None) -> dict[str, str]:
    return dict(value) if isinstance(value, dict) else {}


def _text(params: NotificationParams, key: str) -> str:
    value = _text_or_none(params, key)
    if value is None:
        raise NotificationTextError(f"param {key!r} is required")
    return value


def _text_or_none(params: NotificationParams, key: str) -> str | None:
    value = params.get(key)
    return value if isinstance(value, str) and value else None
