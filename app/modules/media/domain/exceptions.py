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


class MediaUnreadableError(ApplicationError):
    """The stored file is not a decodable image (MEDIA_UNREADABLE)."""

    def __init__(self) -> None:
        super().__init__("MEDIA_UNREADABLE")


class MediaUploadMissingError(ApplicationError):
    """The client completed before the PUT reached the store (MEDIA_UPLOAD_MISSING)."""

    def __init__(self) -> None:
        super().__init__("MEDIA_UPLOAD_MISSING")


class UnsupportedImageFormat(Exception):
    """The bytes are not JPEG, PNG or HEIC, whatever type was declared."""


class UnreadableImage(Exception):
    """The bytes have a supported format but cannot be decoded."""


class MediaInUseError(ApplicationError):
    """The object is attached or retained and cannot be discarded (MEDIA_IN_USE)."""

    def __init__(self) -> None:
        super().__init__("MEDIA_IN_USE")
