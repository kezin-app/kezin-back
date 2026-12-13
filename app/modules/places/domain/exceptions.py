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


class CatalogItemInvalidError(ApplicationError):
    """A city, district or category of the body is unknown or inactive (owner catalogs)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self, field_name: str) -> None:
        super().__init__("CATALOG_ITEM_INVALID", _field_error(field_name, "catalog_item_invalid"))


class PlaceKindFieldsInvalidError(ApplicationError):
    """The fields do not fit the kind: hours and exceptions belong to venues, access rules to
    nature places."""

    presentation = ErrorPresentation.INLINE

    def __init__(self, field_name: str) -> None:
        super().__init__(
            "PLACE_KIND_FIELDS_INVALID", _field_error(field_name, "place_kind_fields_invalid")
        )


class PlaceHoursInvalidError(ApplicationError):
    """Opening hours, an exception or a season window cannot be stored."""

    presentation = ErrorPresentation.INLINE

    def __init__(self, field_name: str) -> None:
        super().__init__("PLACE_HOURS_INVALID", _field_error(field_name, "place_hours_invalid"))


class PlacePhotoInvalidError(ApplicationError):
    """A photo is listed twice or cannot be attached (unknown, not ready, not a place photo)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("PLACE_PHOTO_INVALID", _field_error("photos", "place_photo_invalid"))


class PlacePhotoAltTextRequiredError(ApplicationError):
    """A photo has no Russian alt text."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "PLACE_PHOTO_ALT_TEXT_REQUIRED",
            _field_error("photos", "place_photo_alt_text_required"),
        )


class PlaceArchivedError(ApplicationError):
    """An archived place cannot be edited or archived again."""

    def __init__(self) -> None:
        super().__init__("PLACE_ARCHIVED")


class PlaceChangedError(ApplicationError):
    """The place was saved by someone else since the form read it (BRQ-13 A26, D-39)."""

    def __init__(self) -> None:
        super().__init__("PLACE_CHANGED")


class PlaceNotArchivedError(ApplicationError):
    """Only an archived place can be restored."""

    def __init__(self) -> None:
        super().__init__("PLACE_NOT_ARCHIVED")
