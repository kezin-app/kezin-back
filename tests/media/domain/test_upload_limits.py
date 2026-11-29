import pytest

from app.modules.media.domain.enums import ImagePurpose
from app.modules.media.domain.rules import upload_limits


def test_evidence_limit_is_five_megabytes_and_others_ten() -> None:
    assert upload_limits.max_size_bytes(ImagePurpose.REPORT_EVIDENCE) == 5 * 1024 * 1024
    for purpose in set(ImagePurpose) - {ImagePurpose.REPORT_EVIDENCE}:
        assert upload_limits.max_size_bytes(purpose) == 10 * 1024 * 1024


@pytest.mark.parametrize(
    ("purpose", "size", "accepted"),
    [
        (ImagePurpose.AVATAR, 10 * 1024 * 1024, True),
        (ImagePurpose.AVATAR, 12 * 1024 * 1024, False),
        (ImagePurpose.AVATAR, 0, False),
        (ImagePurpose.REPORT_EVIDENCE, 5 * 1024 * 1024, True),
        (ImagePurpose.REPORT_EVIDENCE, 5 * 1024 * 1024 + 1, False),
    ],
)
def test_size_window(purpose: ImagePurpose, size: int, accepted: bool) -> None:
    assert upload_limits.is_within_size_limit(purpose, size) is accepted


def test_place_photo_is_not_an_app_upload_purpose() -> None:
    assert not upload_limits.is_app_upload_purpose(ImagePurpose.PLACE_PHOTO)
    assert upload_limits.is_app_upload_purpose(ImagePurpose.AVATAR)


def test_only_report_evidence_is_never_public() -> None:
    assert not upload_limits.is_public_purpose(ImagePurpose.REPORT_EVIDENCE)
    for purpose in set(ImagePurpose) - {ImagePurpose.REPORT_EVIDENCE}:
        assert upload_limits.is_public_purpose(purpose)


@pytest.mark.parametrize(
    ("content_type", "accepted"),
    [
        ("image/jpeg", True),
        ("image/png", True),
        ("image/heic", True),
        ("image/gif", False),
        ("application/pdf", False),
    ],
)
def test_content_types(content_type: str, accepted: bool) -> None:
    assert upload_limits.is_allowed_content_type(content_type) is accepted
