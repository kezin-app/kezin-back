from app.common.exceptions.base import ApplicationError


class CityNotFoundError(ApplicationError):
    """The city does not exist or is archived (`CITY_NOT_FOUND`)."""

    def __init__(self) -> None:
        super().__init__("CITY_NOT_FOUND")
