from datetime import datetime

from app.common.exceptions.base import ApplicationError


class EventNotFoundError(ApplicationError):
    """EVENT_NOT_FOUND (404, owner events): the event does not exist or the caller may not see
    it."""

    def __init__(self) -> None:
        super().__init__("EVENT_NOT_FOUND")


class NotEventOrganizerError(ApplicationError):
    """NOT_EVENT_ORGANIZER (403, owner participations): the operation is for the Organizer."""

    def __init__(self) -> None:
        super().__init__("NOT_EVENT_ORGANIZER")


class AttendanceNotAvailableError(ApplicationError):
    """ATTENDANCE_NOT_AVAILABLE (409): the event is not published, is cancelled (BRQ-06 A9) or
    has no attendance state yet."""

    def __init__(self) -> None:
        super().__init__("ATTENDANCE_NOT_AVAILABLE")


class QrCodeInvalidError(ApplicationError):
    """QR_CODE_INVALID (422): not a Kezin event code, a bad tag or a stale key version."""

    def __init__(self) -> None:
        super().__init__("QR_CODE_INVALID")


class QrCodeOtherEventError(ApplicationError):
    """QR_CODE_OTHER_EVENT (409): a valid code of another event (BRQ-06 A6)."""

    def __init__(self) -> None:
        super().__init__("QR_CODE_OTHER_EVENT")


class QrCodeNotYetValidError(ApplicationError):
    """QR_CODE_NOT_YET_VALID (409): before start - 1 h; `retry_at` is the window start (A1)."""

    def __init__(self, retry_at: datetime) -> None:
        super().__init__("QR_CODE_NOT_YET_VALID", {"retry_at": retry_at})


class QrCodeExpiredError(ApplicationError):
    """QR_CODE_EXPIRED (409): after end + 2 h (A1, AC2)."""

    def __init__(self) -> None:
        super().__init__("QR_CODE_EXPIRED")


class OrganizerCannotScanError(ApplicationError):
    """ORGANIZER_CANNOT_SCAN (409): the Organizer's record is the automatic one (R11)."""

    def __init__(self) -> None:
        super().__init__("ORGANIZER_CANNOT_SCAN")


class ScanJoinRefusedError(ApplicationError):
    """A scanner join refused by participations, under the code the scan contract names for the
    reason (`domain/rules/scan_join_refusal.py`). EVENT_FULL carries no Waitlist offer (BRQ-05
    A13)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
