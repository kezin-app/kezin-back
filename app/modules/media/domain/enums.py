from enum import StrEnum


class ImagePurpose(StrEnum):
    AVATAR = "avatar"
    COVER = "cover"
    EVENT_PHOTO = "event_photo"
    REPORT_EVIDENCE = "report_evidence"
    PLACE_PHOTO = "place_photo"


class MediaStatus(StrEnum):
    UPLOADING = "uploading"
    READY = "ready"
    REJECTED = "rejected"


class RejectionReason(StrEnum):
    TOO_LARGE = "too_large"
    UNSUPPORTED_FORMAT = "unsupported_format"
    UNREADABLE = "unreadable"


class MediaVisibility(StrEnum):
    VISIBLE = "visible"
    HIDDEN = "hidden"
    REMOVED = "removed"


class DeclaredContentType(StrEnum):
    JPEG = "image/jpeg"
    PNG = "image/png"
    HEIC = "image/heic"


class AttachmentOwnerModule(StrEnum):
    USERS = "users"
    EVENTS = "events"
    REPORTS = "reports"
    PLACES = "places"
