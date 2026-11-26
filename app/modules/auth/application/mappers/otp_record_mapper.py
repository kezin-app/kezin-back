from uuid import UUID

from app.common.exceptions.base import ApplicationError
from app.modules.auth.domain.exceptions import (
    OtpCodeExpiredError,
    OtpCodeInvalidatedError,
    OtpCodeInvalidError,
    OtpRequestNotFoundError,
)
from app.modules.auth.domain.rules.otp import OtpAttemptDecision, OtpAttemptOutcome, OtpRecord


def verified_record(decision: OtpAttemptDecision, otp_request_id: UUID) -> OtpRecord:
    """The redeemed record, or the error of a failed attempt (shared by the SMS sign-in and the
    phone verification)."""
    outcome = decision.outcome
    if outcome is OtpAttemptOutcome.VERIFIED and decision.record is not None:
        return decision.record
    error: ApplicationError
    if outcome is OtpAttemptOutcome.INVALID and decision.attempts_left is not None:
        error = OtpCodeInvalidError(attempts_left=decision.attempts_left)
    elif outcome is OtpAttemptOutcome.INVALIDATED:
        error = OtpCodeInvalidatedError()
    elif outcome is OtpAttemptOutcome.EXPIRED:
        error = OtpCodeExpiredError()
    else:
        error = OtpRequestNotFoundError()
    error.log_context["otp_request_id"] = str(otp_request_id)
    raise error
