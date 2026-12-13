"""Staff alert rules (BRQ-13 A2, A13, A14, A17, R7, R11; `notifications.md` §2
`notification_staff_alerts`, §6; Decisions D-20, D-35; SPEC N-6).

A staff alert is one row, idempotent on (alert type, object id, recipient, `params.threshold`)
through the unique partial index `ux_notification_staff_alerts_idempotency` (only alerts with an
object id; no alert type whitelists `threshold` yet, so it is blank for all of them). A new
row requests one e-mail run; `case_deadline_80` also requests the browser web push (story 20-14
sends it). The alert type set is closed (`StaffAlertType`, `AdminStaffAlertType`).
"""

from collections.abc import Collection, Mapping
from datetime import datetime
from typing import Final
from uuid import UUID

from app.common.contracts.accounts import StaffRole
from app.modules.notifications.domain.enums import StaffAlertType
from app.modules.notifications.domain.rules.params import (
    ParamNotAllowedError,
    build_staff_alert_params,
)

SEND_STAFF_ALERT_EMAIL_JOB_NAME: Final = "notifications.send_staff_alert_email"
SEND_STAFF_WEB_PUSH_JOB_NAME: Final = "notifications.send_staff_web_push"

# Only the 80 % case deadline goes by browser web push (BRQ-13 A2; Decision D-35).
WEB_PUSH_ALERT_TYPES: Final = frozenset({StaffAlertType.CASE_DEADLINE_80})

STAFF_ROLES: Final[tuple[StaffRole, ...]] = ("super_admin", "admin", "moderator", "support")
# Recipients of the alerts raised by the module's own subscribers (Decision D-20; BRQ-13 S5, A17).
ADMIN_ROLES: Final[tuple[StaffRole, ...]] = ("super_admin", "admin")
# A registration waiting for an age check (BRQ-13 A27, D-39).
AGE_REVIEW_ROLES: Final[tuple[StaffRole, ...]] = ("super_admin", "admin", "moderator")
SUPER_ADMIN_ROLES: Final[tuple[StaffRole, ...]] = ("super_admin",)

# A staff account that cannot act gets no e-mail (`StaffAccountState.account_state`).
NO_EMAIL_ACCOUNT_STATES: Final = frozenset({"disabled"})

STAFF_ACCOUNT_OBJECT_TYPE: Final = "staff_account"
INCIDENT_OBJECT_TYPE: Final = "incident"
AUDIT_ENTRY_OBJECT_TYPE: Final = "audit_entry"


def parse_alert_type(value: str) -> StaffAlertType | None:
    """The alert type, or None outside the closed set."""
    try:
        return StaffAlertType(value)
    except ValueError:
        return None


def alert_roles(roles: Collection[str]) -> tuple[StaffRole, ...] | None:
    """The distinct staff roles in a stable order, or None when one is not a staff role."""
    if any(role not in STAFF_ROLES for role in roles):
        return None
    return tuple(role for role in STAFF_ROLES if role in roles)


def staff_alert_email_queueing_lock(alert_id: UUID) -> str:
    """One e-mail run per alert (outbox-jobs.md `<module>.<job>:<entity_id>:<version>`)."""
    return f"{SEND_STAFF_ALERT_EMAIL_JOB_NAME}:{alert_id}:1"


def staff_web_push_queueing_lock(alert_id: UUID) -> str:
    return f"{SEND_STAFF_WEB_PUSH_JOB_NAME}:{alert_id}:1"


def clean_alert_params(
    alert_type: StaffAlertType, raw: Mapping[str, str | int | datetime | None]
) -> tuple[dict[str, str], tuple[str, ...]]:
    """The whitelisted params and the keys left out (unknown key or malformed value). The port
    raises nothing, so a bad key is dropped rather than failing the caller's transaction."""
    params: dict[str, str] = {}
    dropped: list[str] = []
    for key, value in raw.items():
        try:
            params.update(build_staff_alert_params(alert_type, {key: value}))
        except ParamNotAllowedError:
            dropped.append(key)
    return params, tuple(sorted(dropped))


# The staff alert list (story 20-13) shows only the types of `AdminStaffAlertType`: a stored row
# of any other type stays hidden and cannot be marked read. One sort key, `created_at`.
LISTED_ALERT_TYPES: Final = frozenset(StaffAlertType)
STAFF_ALERT_SORT_KEY: Final = "created_at"
STAFF_ALERT_AUDIT_ACTION: Final = "notifications.staff_alert.mark_read"
STAFF_ALERT_AUDIT_OBJECT_TYPE: Final = "staff_alert"
# `AdminStaffAlert.object_type`: a stored value outside this set is answered as null.
LISTED_OBJECT_TYPES: Final = frozenset(
    {
        "case",
        "case_group",
        "incident",
        "user",
        "deletion",
        STAFF_ACCOUNT_OBJECT_TYPE,
        AUDIT_ENTRY_OBJECT_TYPE,
        "kz_user_count",
    }
)
