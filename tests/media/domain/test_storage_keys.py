from uuid import uuid4

from app.modules.media.domain.enums import ImagePurpose
from app.modules.media.domain.rules import storage_keys


def test_staging_key_uses_the_media_id() -> None:
    media_id = uuid4()
    assert storage_keys.staging_key("staging", media_id) == f"staging/{media_id}"


def test_public_name_is_random_and_not_an_id() -> None:
    first, second = storage_keys.new_unique_name(), storage_keys.new_unique_name()
    assert first != second
    assert len(first) >= 43


def test_public_purposes_go_to_the_public_prefix() -> None:
    media_id = uuid4()
    key = storage_keys.processed_key(
        purpose=ImagePurpose.AVATAR,
        media_id=media_id,
        stored_content_type="image/jpeg",
        public_prefix="public",
        restricted_prefix="restricted",
        unique_name="tok",
    )
    assert key == "public/avatar/tok.jpg"
    assert str(media_id) not in key


def test_report_evidence_goes_to_the_restricted_prefix() -> None:
    media_id = uuid4()
    key = storage_keys.processed_key(
        purpose=ImagePurpose.REPORT_EVIDENCE,
        media_id=media_id,
        stored_content_type="image/png",
        public_prefix="public",
        restricted_prefix="restricted",
        unique_name="tok",
    )
    assert key == f"restricted/{media_id}"


def test_cdn_url_joins_base_and_key_with_one_slash() -> None:
    assert storage_keys.cdn_url("https://cdn.example/media/", "public/a.jpg") == (
        "https://cdn.example/media/public/a.jpg"
    )
