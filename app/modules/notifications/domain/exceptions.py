from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorPresentation


class NotificationTypeLockedError(ApplicationError):
    """A change tries to turn off a type that is always on (BRQ-10 R1; N3, N4, N5, N8, N10,
    N11, N13, N14)."""

    def __init__(self, notification_type: str) -> None:
        super().__init__(
            "NOTIFICATION_TYPE_LOCKED", log_context={"notification_type": notification_type}
        )


class PushTokenKeyUnknownError(ValueError):
    """A stored token names a key the process does not hold: a configuration fault, never a
    sign that the token itself is invalid."""


class PushTokenInvalidError(ApplicationError):
    """The FCM registration token is malformed. Registration runs in the background, so the
    client shows nothing; the token never reaches the details or the log."""

    presentation = ErrorPresentation.SILENT

    def __init__(self) -> None:
        super().__init__("PUSH_TOKEN_INVALID")


class NotificationNotFoundError(ApplicationError):
    """The id is not a live item of the caller: unknown, another user's, expired or dropped
    (BRQ-10 S3, R6). The app opens the target anyway, so the client shows nothing."""

    presentation = ErrorPresentation.SILENT

    def __init__(self) -> None:
        super().__init__("NOTIFICATION_NOT_FOUND")


class StaffAlertNotFoundError(ApplicationError):
    """The id is not an alert addressed to the signed-in staff member, by role or by name, of a
    known alert type (story 20-13; `admin_notifications_mark_staff_alert_read`)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_STAFF_ALERT_NOT_FOUND")
