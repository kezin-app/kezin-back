"""Which uploads are accepted (BRQ-02 R12; BRQ-04 R7; BRQ-11 4.7; D-24).

Pure data and decisions: purposes, the size limit per purpose and the allowed formats.
"""

from typing import Final

from app.modules.media.domain.enums import DeclaredContentType, ImagePurpose

MAX_IMAGE_BYTES: Final = 10 * 1024 * 1024
MAX_EVIDENCE_BYTES: Final = 5 * 1024 * 1024
PRESIGNED_PUT_SECONDS: Final = 15 * 60
ALT_TEXT_MAX_LENGTH: Final = 120

# Purposes whose processed file is served from the public-read prefix once ready and visible.
PUBLIC_PURPOSES: Final = frozenset(
    {
        ImagePurpose.AVATAR,
        ImagePurpose.COVER,
        ImagePurpose.EVENT_PHOTO,
        ImagePurpose.PLACE_PHOTO,
    }
)
# `place_photo` is reserved by staff through the admin routes only.
APP_UPLOAD_PURPOSES: Final = frozenset(ImagePurpose) - {ImagePurpose.PLACE_PHOTO}
ALLOWED_CONTENT_TYPES: Final = frozenset(item.value for item in DeclaredContentType)


def max_size_bytes(purpose: ImagePurpose) -> int:
    return MAX_EVIDENCE_BYTES if purpose is ImagePurpose.REPORT_EVIDENCE else MAX_IMAGE_BYTES


def is_public_purpose(purpose: ImagePurpose) -> bool:
    return purpose in PUBLIC_PURPOSES


def is_app_upload_purpose(purpose: ImagePurpose) -> bool:
    return purpose in APP_UPLOAD_PURPOSES


def is_allowed_content_type(content_type: str) -> bool:
    return content_type in ALLOWED_CONTENT_TYPES


def is_within_size_limit(purpose: ImagePurpose, size_bytes: int) -> bool:
    return 1 <= size_bytes <= max_size_bytes(purpose)
