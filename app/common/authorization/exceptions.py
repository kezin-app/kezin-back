from datetime import datetime
from typing import Any
from uuid import UUID

from app.common.authorization.restriction import (
    RestrictedSessionRejection,
    RestrictionDefect,
    RestrictionKind,
)
from app.common.exceptions.base import ApplicationError
from app.common.localization.service import translate
from app.common.responses.error_response import ErrorPresentation

ACCOUNT_SUSPENDED = "ACCOUNT_SUSPENDED"
ACCOUNT_BANNED = "ACCOUNT_BANNED"

STATUS_REASON_KEY_PREFIX = "status_reason_"
GENERIC_STATUS_REASON_KEY = "status_reason_generic"


def localized_status_reason(status_reason_code: str | None) -> str:
    """The reason of a suspension or ban in the request language (BRQ-01 A19).

    `status_reason_code` is a users reason key; an unknown or missing key reads the generic text,
    so the client always has a reason to show.
    """
    if status_reason_code:
        key = f"{STATUS_REASON_KEY_PREFIX}{status_reason_code}"
        text = translate(key)
        if text != key:
            return text
    return translate(GENERIC_STATUS_REASON_KEY)


class _AccountRestrictedError(ApplicationError):
    presentation = ErrorPresentation.FULL_SCREEN

    def __init__(
        self,
        code: str,
        *,
        blocked_until: datetime | None,
        status_reason_code: str | None,
        appeal_case_id: UUID | None,
        defect: RestrictionDefect | None,
    ) -> None:
        details: dict[str, Any] = {"status_reason": localized_status_reason(status_reason_code)}
        if blocked_until is not None:
            details["blocked_until"] = blocked_until
        if appeal_case_id is not None:
            details["appeal_case_id"] = appeal_case_id
        log_context: dict[str, object] = {"restricted_session": True}
        if defect is not None:
            log_context["defect"] = defect.value
        super().__init__(code, details, log_context=log_context)


class AccountSuspendedError(_AccountRestrictedError):
    def __init__(
        self,
        *,
        blocked_until: datetime | None = None,
        status_reason_code: str | None = None,
        appeal_case_id: UUID | None = None,
        defect: RestrictionDefect | None = None,
    ) -> None:
        super().__init__(
            ACCOUNT_SUSPENDED,
            blocked_until=blocked_until,
            status_reason_code=status_reason_code,
            appeal_case_id=appeal_case_id,
            defect=defect,
        )


class AccountBannedError(_AccountRestrictedError):
    def __init__(
        self,
        *,
        blocked_until: datetime | None = None,
        status_reason_code: str | None = None,
        appeal_case_id: UUID | None = None,
        defect: RestrictionDefect | None = None,
    ) -> None:
        super().__init__(
            ACCOUNT_BANNED,
            blocked_until=blocked_until,
            status_reason_code=status_reason_code,
            appeal_case_id=appeal_case_id,
            defect=defect,
        )


def restricted_session_error(rejection: RestrictedSessionRejection) -> ApplicationError:
    error_type = (
        AccountSuspendedError if rejection.kind is RestrictionKind.SUSPENDED else AccountBannedError
    )
    return error_type(
        blocked_until=rejection.blocked_until,
        status_reason_code=rejection.status_reason_code,
        appeal_case_id=rejection.appeal_case_id,
        defect=rejection.defect,
    )
