"""The whitelist builder of `notifications.params` (BRQ-10 R4, 4.9; BR-140; `notifications.md` §2).

Params hold only what a text needs: event title, times, a public place or meeting point, case
number, rule code, decision dates, a chat preview of at most 60 characters, the export link expiry,
the sign-in platform, the N4 old/new values and the staff-written incident texts (SPEC N-4). Any
other key is a programming error, so a phone number, a Private Event address or an author name can
never reach a row, a center item or a push.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Final

from app.modules.notifications.domain.enums import NotificationType, StaffAlertType

type ParamValue = str | dict[str, str]
type NotificationParams = dict[str, ParamValue]
type RawParamValue = str | datetime | Mapping[str, str | datetime]

T = NotificationType
S = StaffAlertType

CHAT_PREVIEW_MAX_LENGTH: Final = 60
EVENT_TITLE_MAX_LENGTH: Final = 80
SUPPORTED_LANGUAGES: Final = frozenset({"ru", "kk", "en"})

EVENT_TITLE: Final = "event_title"
START_AT: Final = "start_at"
END_AT: Final = "end_at"
PLACE_NAME: Final = "place_name"
MEETING_POINT: Final = "meeting_point"
CASE_NUMBER: Final = "case_number"
RULE_CODE: Final = "rule_code"
ENDS_AT: Final = "ends_at"
APPEAL_UNTIL: Final = "appeal_until"
PREVIEW: Final = "preview"
LINK_EXPIRES_AT: Final = "link_expires_at"
PLATFORM: Final = "platform"
OLD: Final = "old"
NEW: Final = "new"
INCIDENT_TEXTS: Final = "incident_texts"

DUE_AT: Final = "due_at"
INCIDENT_NUMBER: Final = "incident_number"
USER_COUNT: Final = "user_count"
LOCKED_UNTIL: Final = "locked_until"

DATETIME_KEYS: Final = frozenset(
    {START_AT, END_AT, ENDS_AT, APPEAL_UNTIL, LINK_EXPIRES_AT, DUE_AT, LOCKED_UNTIL}
)
LOCATION_KEYS: Final = frozenset({PLACE_NAME, MEETING_POINT})
CHANGE_KEYS: Final = (START_AT, END_AT, PLACE_NAME, MEETING_POINT)
PLATFORMS: Final = frozenset({"ios", "android", "web"})

ALLOWED_PARAMS: Final[Mapping[NotificationType, frozenset[str]]] = MappingProxyType(
    {
        T.JOIN_REQUEST_RECEIVED: frozenset({EVENT_TITLE}),
        T.JOIN_REQUEST_DECIDED: frozenset({EVENT_TITLE}),
        T.WAITLIST_PROMOTED: frozenset({EVENT_TITLE}),
        T.EVENT_CHANGED: frozenset({EVENT_TITLE, OLD, NEW}),
        T.EVENT_CANCELLED: frozenset({EVENT_TITLE}),
        T.REMINDER_24H: frozenset({EVENT_TITLE, START_AT}),
        T.REMINDER_2H: frozenset({EVENT_TITLE, START_AT, PLACE_NAME, MEETING_POINT}),
        T.EVENT_REVIEW_STATUS: frozenset({EVENT_TITLE, RULE_CODE}),
        T.CHAT_MESSAGE: frozenset({EVENT_TITLE, PREVIEW}),
        T.CASE_UPDATE: frozenset({CASE_NUMBER}),
        T.DECISION_APPLIED: frozenset({RULE_CODE, ENDS_AT, APPEAL_UNTIL}),
        T.EVENT_INVITATION: frozenset({EVENT_TITLE}),
        T.ACCOUNT_SECURITY: frozenset({PLATFORM}),
        T.DATA_EXPORT: frozenset({LINK_EXPIRES_AT}),
        T.CHECK_OFF_REMINDER: frozenset({EVENT_TITLE}),
        T.MARKETING_RECOMMENDATION: frozenset({EVENT_TITLE}),
        T.MARKETING_NEWS: frozenset(),
        T.INCIDENT_NOTICE: frozenset({INCIDENT_TEXTS}),
    }
)

# Ids and counts only, never personal data (BRQ-13 R7, R14).
ALLOWED_STAFF_PARAMS: Final[Mapping[StaffAlertType, frozenset[str]]] = MappingProxyType(
    {
        S.CASE_DEADLINE_80: frozenset({CASE_NUMBER, DUE_AT}),
        S.CASE_OVERDUE: frozenset({CASE_NUMBER}),
        S.EMERGENCY_ADMIN_ACTIVITY: frozenset(),
        S.DAILY_USERS_THRESHOLD: frozenset({USER_COUNT}),
        S.INCIDENT_REGISTERED: frozenset({INCIDENT_NUMBER}),
        S.INCIDENT_DEADLINE_75: frozenset({INCIDENT_NUMBER, DUE_AT}),
        S.INCIDENT_OVERDUE: frozenset({INCIDENT_NUMBER}),
        S.DELETION_DUE_SOON: frozenset({DUE_AT}),
        S.STAFF_ACCOUNT_LOCKED: frozenset({LOCKED_UNTIL}),
        S.AGE_REVIEW_QUEUED: frozenset(),
        S.AUDIT_CHAIN_MISMATCH: frozenset(),
    }
)


class ParamNotAllowedError(ValueError):
    """A param outside the whitelist or with a malformed value: a programming error."""


def build_notification_params(
    notification_type: NotificationType,
    raw: Mapping[str, RawParamValue | None],
    *,
    is_private_event: bool,
) -> NotificationParams:
    """The params to store for one notification. `None` and blank values are left out; location
    texts are left out for a private event (BRQ-10 R4, BRQ-04 R8; Decision Q-NOTIFICATIONS-11).
    `is_private_event` has no default, so no caller can forget it."""
    allowed = ALLOWED_PARAMS[notification_type]
    params: NotificationParams = {}
    for key, value in raw.items():
        if key not in allowed:
            raise ParamNotAllowedError(f"{notification_type}: param {key!r} is not allowed")
        if value is None or (is_private_event and key in LOCATION_KEYS):
            continue
        cleaned = _clean_value(key, value, is_private_event=is_private_event)
        if cleaned != "":
            params[key] = cleaned
    return params


def build_staff_alert_params(
    alert_type: StaffAlertType, raw: Mapping[str, str | int | datetime | None]
) -> dict[str, str]:
    allowed = ALLOWED_STAFF_PARAMS[alert_type]
    params: dict[str, str] = {}
    for key, value in raw.items():
        if key not in allowed:
            raise ParamNotAllowedError(f"{alert_type}: param {key!r} is not allowed")
        if value is None:
            continue
        if key == USER_COUNT:
            params[key] = str(_count(value))
            continue
        params[key] = _scalar(key, value)
    return params


def cut_chat_preview(text: str) -> str:
    """At most 60 characters of a chat message, ellipsis included (BRQ-10 R4)."""
    preview = " ".join(text.split())
    if len(preview) <= CHAT_PREVIEW_MAX_LENGTH:
        return preview
    return preview[: CHAT_PREVIEW_MAX_LENGTH - 1].rstrip() + "…"


def _clean_value(key: str, value: RawParamValue, *, is_private_event: bool) -> ParamValue:
    if key in (OLD, NEW):
        return _change_values(key, value, is_private_event=is_private_event)
    if key == INCIDENT_TEXTS:
        return _incident_texts(value)
    text = _scalar(key, value)
    if key == PREVIEW:
        return cut_chat_preview(text)
    if key == EVENT_TITLE:
        return text[:EVENT_TITLE_MAX_LENGTH]
    if key == PLATFORM and text not in PLATFORMS:
        raise ParamNotAllowedError(f"platform {text!r} is not allowed")
    return text


def _change_values(key: str, value: RawParamValue, *, is_private_event: bool) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise ParamNotAllowedError(f"param {key!r} must be a mapping")
    values: dict[str, str] = {}
    for field, field_value in value.items():
        if field not in CHANGE_KEYS:
            raise ParamNotAllowedError(f"{key}.{field} is not allowed")
        if is_private_event and field in LOCATION_KEYS:
            continue
        values[field] = "" if field_value is None else _scalar(field, field_value)
    return values


def _incident_texts(value: RawParamValue) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise ParamNotAllowedError("incident_texts must be a mapping of language to text")
    texts: dict[str, str] = {}
    for language, text in value.items():
        if language not in SUPPORTED_LANGUAGES or not isinstance(text, str):
            raise ParamNotAllowedError(f"incident_texts[{language!r}] is not allowed")
        if text.strip():
            texts[language] = text.strip()
    if not texts:
        raise ParamNotAllowedError("incident_texts needs at least one text")
    return texts


def _scalar(key: str, value: object) -> str:
    if key in DATETIME_KEYS:
        return _instant(key, value).astimezone(UTC).isoformat()
    if not isinstance(value, str):
        raise ParamNotAllowedError(f"param {key!r} must be text")
    return value.strip()


def _instant(key: str, value: object) -> datetime:
    """An aware datetime, or its ISO 8601 text (the `StaffAlertService` params are text)."""
    instant = value
    if isinstance(value, str):
        try:
            instant = datetime.fromisoformat(value)
        except ValueError as error:
            raise ParamNotAllowedError(f"param {key!r} is not an ISO 8601 time") from error
    if not isinstance(instant, datetime) or instant.tzinfo is None:
        raise ParamNotAllowedError(f"param {key!r} must be an aware datetime")
    return instant


def _count(value: object) -> int:
    count = int(value) if isinstance(value, str) and value.isdigit() else value
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ParamNotAllowedError("user_count must be a non-negative integer")
    return count
