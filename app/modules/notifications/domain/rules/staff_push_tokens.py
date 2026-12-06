"""Staff web-push tokens (BRQ-13 A2, R7, R11; `notifications.md` §2
`notification_staff_push_tokens`; Decision D-35; story 20-14).

A staff browser registers one FCM web-push token per staff session. The token is kept when the
session ends by idleness, so the 80 % deadline alert still reaches a browser whose session timed
out; any other session revocation, the account's deletion, an FCM rejection or 30 days without a
new registration remove it.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from app.modules.notifications.domain.rules.staff_alerts import LISTED_OBJECT_TYPES

# `auth.session.revoked` reason that keeps the staff token (Decision D-35).
TOKEN_KEPT_REVOKE_REASONS: Final = frozenset({"idle_timeout"})

PURGE_STALE_STAFF_PUSH_TOKENS_JOB_NAME: Final = "notifications.purge_stale_staff_push_tokens"
STAFF_PUSH_TOKEN_MAX_AGE: Final = timedelta(days=30)

STAFF_PUSH_TOKEN_AUDIT_OBJECT_TYPE: Final = "staff_push_token"
REGISTER_STAFF_PUSH_TOKEN_AUDIT_ACTION: Final = "notifications.staff_push_token.register"
DELETE_STAFF_PUSH_TOKEN_AUDIT_ACTION: Final = "notifications.staff_push_token.delete"

# Data keys of the web push read by the Web Admin service worker (Story 202.13).
PUSH_TITLE: Final = "title"
PUSH_ALERT_ID: Final = "alert_id"
PUSH_OBJECT_TYPE: Final = "object_type"
PUSH_OBJECT_ID: Final = "object_id"


def keeps_staff_push_token(revoke_reason: str) -> bool:
    """Whether a revoked staff session keeps its web-push token."""
    return revoke_reason in TOKEN_KEPT_REVOKE_REASONS


def stale_cutoff(now: datetime) -> datetime:
    """Tokens last registered before this moment are purged."""
    return now - STAFF_PUSH_TOKEN_MAX_AGE


def staff_web_push_data(
    title: str, alert_id: UUID, object_type: str | None, object_id: UUID | None
) -> Mapping[str, str]:
    """The data of one staff web push: the localized alert title, the alert id and the linked
    object, nothing else (BRQ-13 R7). An object type outside the alert list's enum is left out
    with its id, as the list answers it null; FCM data values are strings, so a missing value is
    a missing key."""
    data = {PUSH_TITLE: title, PUSH_ALERT_ID: str(alert_id)}
    if object_type is not None and object_type in LISTED_OBJECT_TYPES:
        data[PUSH_OBJECT_TYPE] = object_type
        if object_id is not None:
            data[PUSH_OBJECT_ID] = str(object_id)
    return data
