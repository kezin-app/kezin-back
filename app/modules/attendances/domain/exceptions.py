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
