import logging
from datetime import date, datetime

from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorOffer, ErrorPresentation


class TokenExpiredError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("TOKEN_EXPIRED")


class InvalidTokenError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("INVALID_TOKEN")


class RefreshTokenInvalidError(ApplicationError):
    """The refresh token is unknown, or it was rotated already and is presented again."""

    def __init__(self) -> None:
        super().__init__("REFRESH_TOKEN_INVALID")


class SessionNotFoundError(ApplicationError):
    """No active session of the caller has this id (another user's id included)."""

    def __init__(self) -> None:
        super().__init__("SESSION_NOT_FOUND")


class SessionRevokedError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("SESSION_REVOKED")


class SessionExpiredError(ApplicationError):
    """The session's refresh lifetime is over (BRQ-01 A18); the user signs in again."""

    def __init__(self) -> None:
        super().__init__("SESSION_EXPIRED")


class SessionIdleExpiredError(ApplicationError):
    """A staff session had no authenticated request for 30 minutes (BRQ-13 A16); the staff member
    signs in again."""

    def __init__(self) -> None:
        super().__init__("SESSION_IDLE_EXPIRED")


class AccountDeletionPendingError(ApplicationError):
    """The account waits for deletion (BRQ-01 A19); no session is usable or issued."""

    presentation = ErrorPresentation.FULL_SCREEN

    def __init__(self, *, deletion_due_on: date | None) -> None:
        details = {"deletion_due_on": deletion_due_on} if deletion_due_on is not None else {}
        super().__init__("ACCOUNT_DELETION_PENDING", details)


class AccountNotAvailableError(Exception):
    """No session can be issued: the account is unknown or deleted.

    Not an API error: a caller resolves the account before it asks for a session, so reaching
    this is a defect (answered as INTERNAL_ERROR).
    """


class InvalidPhoneNumberError(ApplicationError):
    """The phone is not an E.164 number (BRQ-01 A7); no SMS is sent."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "INVALID_PHONE_NUMBER",
            {"field_errors": [{"field_name": "phone", "message": "invalid_phone_number"}]},
        )


class ClientInstanceRequiredError(ApplicationError):
    """A code request without `X-Client-Instance`, the key of the per-device limit (R8)."""

    def __init__(self) -> None:
        super().__init__("CLIENT_INSTANCE_REQUIRED")


class OtpResendTooEarlyError(ApplicationError):
    """A new code to the number within 60 s of the last one (BRQ-01 R7, AC6)."""

    def __init__(self, *, retry_at: datetime) -> None:
        super().__init__("OTP_RESEND_TOO_EARLY", {"retry_at": retry_at})


class OtpNumberLimitReachedError(ApplicationError):
    """The number has 5 codes in the rolling hour, or is blocked (BRQ-01 R8, A11, AC7)."""

    def __init__(self, *, retry_at: datetime) -> None:
        super().__init__("OTP_NUMBER_LIMIT_REACHED", {"retry_at": retry_at})


class OtpDeviceLimitReachedError(ApplicationError):
    """The device has 10 code requests in the rolling hour, or is blocked (BRQ-01 R8, A11)."""

    def __init__(self, *, retry_at: datetime) -> None:
        super().__init__("OTP_DEVICE_LIMIT_REACHED", {"retry_at": retry_at})


class OtpDeliveryFailedError(ApplicationError):
    """The SMS provider did not accept the code (BRQ-01 A10); the client offers Apple / Google."""

    def __init__(self, *, phone_tail: str) -> None:
        super().__init__(
            "OTP_DELIVERY_FAILED",
            {"offer": ErrorOffer.SIGN_IN_WITH_PROVIDER},
            log_context={"phone": phone_tail},
        )


class OtpRequestNotFoundError(ApplicationError):
    """The `otp_request_id` is unknown, used or invalidated (auth.md §8)."""

    def __init__(self) -> None:
        super().__init__("OTP_REQUEST_NOT_FOUND")


class OtpCodeInvalidError(ApplicationError):
    """A wrong code with attempts left (BRQ-01 A8)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self, *, attempts_left: int) -> None:
        super().__init__(
            "OTP_CODE_INVALID",
            {
                "attempts_left": attempts_left,
                "field_errors": [{"field_name": "code", "message": "otp_code_invalid"}],
            },
        )


class OtpCodeInvalidatedError(ApplicationError):
    """The third wrong code invalidated the code (BRQ-01 A8, AC7); a new one is needed."""

    def __init__(self) -> None:
        super().__init__("OTP_CODE_INVALIDATED")


class OtpCodeExpiredError(ApplicationError):
    """The code is older than 5 minutes (BRQ-01 A9, R7); a new one is needed."""

    def __init__(self) -> None:
        super().__init__("OTP_CODE_EXPIRED")


class ProviderNotAvailableOnPlatformError(ApplicationError):
    """Sign in with Apple outside iOS (BRQ-01 §5); refused before the token is verified."""

    def __init__(self, *, provider: str, platform: str | None) -> None:
        super().__init__(
            "PROVIDER_NOT_AVAILABLE_ON_PLATFORM",
            log_context={"provider": provider, "platform": platform or "-"},
        )


class ProviderTokenInvalidError(ApplicationError):
    """An Apple or Google identity token failed verification (signature, issuer, audience,
    expiry, nonce). `reason` names the failed check for the log; the token never is."""

    def __init__(self, *, provider: str, reason: str) -> None:
        super().__init__(
            "PROVIDER_TOKEN_INVALID", log_context={"provider": provider, "reason": reason}
        )


class ProviderUnavailableError(ApplicationError):
    """The provider's signing keys are unreachable and no valid cached key exists, or the
    provider is not configured (an empty audience setting, development only). An outage logs
    ERROR; a missing configuration only WARNING, since it repeats on every attempt."""

    def __init__(self, *, provider: str, reason: str) -> None:
        super().__init__(
            "PROVIDER_UNAVAILABLE", log_context={"provider": provider, "reason": reason}
        )
        if reason == "not_configured":
            self.server_error_log_level = logging.WARNING


class PhoneAlreadyVerifiedError(ApplicationError):
    """Phone verification on an account that already has a phone (auth.md §8)."""

    def __init__(self) -> None:
        super().__init__("PHONE_ALREADY_VERIFIED")


class LinkTokenInvalidError(ApplicationError):
    """The link token of BRQ-01 A12 is unknown, used, expired or was issued to another user."""

    def __init__(self) -> None:
        super().__init__("LINK_TOKEN_INVALID")


class AccountLinkNotAllowedError(ApplicationError):
    """The account link of BRQ-01 A12 cannot proceed (`AccountMergeNotAllowed`, e.g. account A
    already has an identity of the same provider). `reason` is for the log only."""

    def __init__(self, *, reason: str) -> None:
        super().__init__("ACCOUNT_LINK_NOT_ALLOWED", log_context={"reason": reason})


class StaffCredentialsInvalidError(ApplicationError):
    """Wrong e-mail or wrong password: one answer for both, so the e-mail is not revealed
    (BRQ-13 A16)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("STAFF_CREDENTIALS_INVALID")


class StaffAccountLockedError(ApplicationError):
    """Five failed sign-ins lock the account until `blocked_until` (BRQ-13 A16)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self, *, blocked_until: datetime) -> None:
        super().__init__("STAFF_ACCOUNT_LOCKED", {"blocked_until": blocked_until})


class StaffAccountDisabledError(ApplicationError):
    """The staff account is disabled (BRQ-13 4.3); answered only to the correct password."""

    def __init__(self) -> None:
        super().__init__("STAFF_ACCOUNT_DISABLED")


class SetupTokenInvalidError(ApplicationError):
    """The setup link is unknown, used, expired or replaced by a newer one (Decision D-33)."""

    def __init__(self) -> None:
        super().__init__("SETUP_TOKEN_INVALID")


class PasswordTooWeakError(ApplicationError):
    """The new password is on the common-password list or violates the length rules (D-10)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "PASSWORD_TOO_WEAK",
            {"field_errors": [{"field_name": "password", "message": "password_too_weak"}]},
        )
