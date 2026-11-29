from app.common.exceptions.base import ApplicationError


class MediaNotFoundError(ApplicationError):
    """The object does not exist, is not the caller's, or its file was purged (MEDIA_NOT_FOUND)."""

    def __init__(self) -> None:
        super().__init__("MEDIA_NOT_FOUND")
