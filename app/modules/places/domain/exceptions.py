from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorPresentation


def _field_error(field_name: str, message_key: str) -> dict[str, list[dict[str, str]]]:
    return {"field_errors": [{"field_name": field_name, "message": message_key}]}


class CityInvalidError(ApplicationError):
    """`city_id` is not an active catalog city (owner catalogs)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("CITY_INVALID", _field_error("city_id", "city_invalid"))


class PlaceQueryInvalidError(ApplicationError):
    """A combination of query values the schema cannot express: one of a pair missing, or an
    interval that ends before it starts."""

    presentation = ErrorPresentation.INLINE

    def __init__(self, field_name: str) -> None:
        super().__init__("VALIDATION_FAILED", _field_error(field_name, "invalid_value"))


class PlaceNotFoundError(ApplicationError):
    """No place has this id (archived places are still found)."""

    def __init__(self) -> None:
        super().__init__("PLACE_NOT_FOUND")
