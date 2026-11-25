from datetime import datetime

from app.common.authorization.restriction import (
    RestrictedSessionRejection,
    RestrictionClaimDefect,
    RestrictionKind,
)
from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorPresentation

ACCOUNT_SUSPENDED = "ACCOUNT_SUSPENDED"
ACCOUNT_BANNED = "ACCOUNT_BANNED"


class _AccountRestrictedError(ApplicationError):
    presentation = ErrorPresentation.FULL_SCREEN

    def __init__(
        self,
        code: str,
        *,
        blocked_until: datetime | None,
        defect: RestrictionClaimDefect | None,
    ) -> None:
        details = {"blocked_until": blocked_until} if blocked_until is not None else {}
        log_context: dict[str, object] = {"restricted_session": True}
        if defect is not None:
            log_context["defect"] = defect.value
        super().__init__(code, details, log_context=log_context)


class AccountSuspendedError(_AccountRestrictedError):
    def __init__(
        self,
        *,
        blocked_until: datetime | None = None,
        defect: RestrictionClaimDefect | None = None,
    ) -> None:
        super().__init__(ACCOUNT_SUSPENDED, blocked_until=blocked_until, defect=defect)


class AccountBannedError(_AccountRestrictedError):
    def __init__(
        self,
        *,
        blocked_until: datetime | None = None,
        defect: RestrictionClaimDefect | None = None,
    ) -> None:
        super().__init__(ACCOUNT_BANNED, blocked_until=blocked_until, defect=defect)


def restricted_session_error(rejection: RestrictedSessionRejection) -> ApplicationError:
    if rejection.kind is RestrictionKind.SUSPENDED:
        return AccountSuspendedError(
            blocked_until=rejection.blocked_until,
            defect=rejection.defect,
        )
    return AccountBannedError(blocked_until=rejection.blocked_until, defect=rejection.defect)
