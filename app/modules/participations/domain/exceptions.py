from app.common.exceptions.base import ApplicationError


class EventNotFoundError(ApplicationError):
    """The event does not exist, the caller may not see it, or its Organizer blocked the caller
    (EVENT_NOT_FOUND; BRQ-05 A4)."""

    def __init__(self) -> None:
        super().__init__("EVENT_NOT_FOUND")
