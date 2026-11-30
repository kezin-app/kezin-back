from app.common.exceptions.base import ApplicationError


class MediaNotFoundError(ApplicationError):
    """The object does not exist, is not the caller's, or its file was purged (MEDIA_NOT_FOUND)."""

    def __init__(self) -> None:
        super().__init__("MEDIA_NOT_FOUND")


class MediaPurposeNotAllowedError(ApplicationError):
    """`place_photo` is reserved by staff and refused to the app (MEDIA_PURPOSE_NOT_ALLOWED)."""

    def __init__(self) -> None:
        super().__init__("MEDIA_PURPOSE_NOT_ALLOWED")


class MediaTooLargeError(ApplicationError):
    """The declared or real size is over the limit of the purpose (MEDIA_TOO_LARGE)."""

    def __init__(self) -> None:
        super().__init__("MEDIA_TOO_LARGE")


class MediaUnsupportedFormatError(ApplicationError):
    """The type is not JPEG, PNG or HEIC (MEDIA_UNSUPPORTED_FORMAT)."""

    def __init__(self) -> None:
        super().__init__("MEDIA_UNSUPPORTED_FORMAT")
