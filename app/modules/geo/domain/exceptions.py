from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorPresentation


def _field_error(field_name: str, message_key: str) -> dict[str, list[dict[str, str]]]:
    return {"field_errors": [{"field_name": field_name, "message": message_key}]}


class MapProviderUnavailableError(ApplicationError):
    """The geocoding provider timed out, failed or refused for quota (BRQ-14 A5, AC9)."""

    def __init__(self) -> None:
        super().__init__("MAP_PROVIDER_UNAVAILABLE")


class CityInvalidError(ApplicationError):
    """`city_id` is not a catalog city."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("CITY_INVALID", _field_error("city_id", "city_invalid"))


class SearchTextInvalidError(ApplicationError):
    """The search text is shorter than 2 or longer than 200 characters once trimmed."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("VALIDATION_FAILED", _field_error("q", "invalid_value"))
