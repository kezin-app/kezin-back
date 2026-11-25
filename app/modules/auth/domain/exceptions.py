from datetime import date

from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorPresentation


class OtpRecipientRejectedError(ApplicationError):
    def __init__(self) -> None:
        super().__init__(
            "OTP_RECIPIENT_REJECTED",
            {
                "type": "inline",
                "field_errors": [
                    {
                        "field_name": "email",
                        "message": "otp_recipient_rejected",
                    }
                ],
            },
        )


class InvalidLoginRequestError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("INVALID_LOGIN_REQUEST")


class InvalidCredentialsError(ApplicationError):
    def __init__(self, *, attempts_left: int | None = None) -> None:
        details = {"attempts_left": attempts_left} if attempts_left is not None else {}
        super().__init__("INVALID_CREDENTIALS", details)


class LoginRequestAlreadyUsedError(ApplicationError):
    def __init__(self, *, attempts_left: int | None = None) -> None:
        details = {"attempts_left": attempts_left} if attempts_left is not None else {}
        super().__init__("LOGIN_REQUEST_ALREADY_USED", details)


class OtpExpiredError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("OTP_EXPIRED")


class TooManyAttemptsError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("TOO_MANY_ATTEMPTS")


class InvalidOtpError(ApplicationError):
    def __init__(self, *, attempts_left: int) -> None:
        super().__init__("INVALID_OTP", {"attempts_left": attempts_left})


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


class ForbiddenSessionError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("FORBIDDEN")


class SessionRevokedError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("SESSION_REVOKED")


class SessionExpiredError(ApplicationError):
    """The session's refresh lifetime is over (BRQ-01 A18); the user signs in again."""

    def __init__(self) -> None:
        super().__init__("SESSION_EXPIRED")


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
