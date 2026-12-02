from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorPresentation


class EventNotFoundError(ApplicationError):
    """The event does not exist or the viewer may not see it; the reason is never revealed."""

    presentation = ErrorPresentation.FULL_SCREEN

    def __init__(self) -> None:
        super().__init__("EVENT_NOT_FOUND")
