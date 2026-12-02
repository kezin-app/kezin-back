from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorPresentation


class EventNotFoundError(ApplicationError):
    """The event does not exist or the viewer may not see it; the reason is never revealed."""

    presentation = ErrorPresentation.FULL_SCREEN

    def __init__(self) -> None:
        super().__init__("EVENT_NOT_FOUND")


class CityInvalidError(ApplicationError):
    """`city_id` is not an active catalog city."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "CITY_INVALID", {"field_errors": [{"field_name": "city_id", "message": "city_invalid"}]}
        )
