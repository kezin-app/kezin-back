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


class CheckOffNotOpenError(ApplicationError):
    """CHECK_OFF_NOT_OPEN (409): «Кто был» opens at the start (BRQ-06 R3)."""

    def __init__(self) -> None:
        super().__init__("CHECK_OFF_NOT_OPEN")


class CheckOffWindowClosedError(ApplicationError):
    """CHECK_OFF_WINDOW_CLOSED (409): the Organizer's check-off ends at end + 24 h (A7, AC6)."""

    def __init__(self) -> None:
        super().__init__("CHECK_OFF_WINDOW_CLOSED")


class AttendanceUserNotParticipantError(ApplicationError):
    """ATTENDANCE_USER_NOT_PARTICIPANT (422): only going participants are ticked (R3, AC7)."""

    def __init__(self) -> None:
        super().__init__("ATTENDANCE_USER_NOT_PARTICIPANT")


class AttendanceAuthorRecordLockedError(ApplicationError):
    """ATTENDANCE_AUTHOR_RECORD_LOCKED (409): the Organizer's own row is locked (R11)."""

    def __init__(self) -> None:
        super().__init__("ATTENDANCE_AUTHOR_RECORD_LOCKED")


class AttendanceQrRemovalConfirmationRequiredError(ApplicationError):
    """ATTENDANCE_QR_REMOVAL_CONFIRMATION_REQUIRED (409): a record that holds `qr` is removed
    only with `confirm_qr_removal` (S3 step 1, AC13)."""

    def __init__(self) -> None:
        super().__init__("ATTENDANCE_QR_REMOVAL_CONFIRMATION_REQUIRED")


class AttendanceCorrectionWindowOpenError(ApplicationError):
    """ATTENDANCE_CORRECTION_WINDOW_OPEN (409): staff correct records only after end + 24 h,
    once the evaluation has run (BRQ-13 A20, D-ATT-31)."""

    def __init__(self) -> None:
        super().__init__("ATTENDANCE_CORRECTION_WINDOW_OPEN")


class AttendanceCorrectionReasonRequiredError(ApplicationError):
    """ATTENDANCE_CORRECTION_REASON_REQUIRED (422): a staff correction needs a reason of 5 to 500
    characters (BRQ-13 A19, R13; BRQ-06 R5)."""

    def __init__(self) -> None:
        super().__init__("ATTENDANCE_CORRECTION_REASON_REQUIRED")


class AttendanceRecordAlreadyExistsError(ApplicationError):
    """ATTENDANCE_RECORD_ALREADY_EXISTS (409): a staff add for a person who holds a record."""

    def __init__(self) -> None:
        super().__init__("ATTENDANCE_RECORD_ALREADY_EXISTS")


class AttendanceRecordNotFoundError(ApplicationError):
    """ATTENDANCE_RECORD_NOT_FOUND (404): a staff removal of a record that does not exist or was
    already removed."""

    def __init__(self) -> None:
        super().__init__("ATTENDANCE_RECORD_NOT_FOUND")


class AdminCaseLinkInvalidError(ApplicationError):
    """ADMIN_CASE_LINK_INVALID (422, owner common): the case is unknown, closed or not about the
    corrected participant or the event's Organizer (D-ATT-33)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_CASE_LINK_INVALID")
