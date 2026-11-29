import asyncio
from uuid import uuid4

import pytest

from app.modules.media.application.use_cases.get_media import GetMediaUseCase
from app.modules.media.domain.enums import (
    ImagePurpose,
    MediaStatus,
    MediaVisibility,
    RejectionReason,
)
from app.modules.media.domain.exceptions import MediaNotFoundError
from tests.media.fakes import CDN, T0, RepositoryFake, SignerFake, record


def _run(repository: RepositoryFake, signer: SignerFake, media_id, user_id):  # type: ignore[no-untyped-def]
    return asyncio.run(
        GetMediaUseCase(repository, signer, CDN).execute(media_id=media_id, user_id=user_id)
    )


def test_the_owner_sees_a_ready_public_image() -> None:
    item = record()
    dto = _run(RepositoryFake(item), SignerFake(), item.id, item.owner_user_id)

    assert dto.image is not None
    assert dto.image.url == f"{CDN}/public/avatar/token.jpg"
    assert (dto.image.width, dto.image.height, dto.image.alt_text) == (400, 300, "A face")
    assert dto.created_at == T0


def test_another_users_object_is_not_found() -> None:
    item = record()
    with pytest.raises(MediaNotFoundError):
        _run(RepositoryFake(item), SignerFake(), item.id, uuid4())


def test_an_unknown_id_is_not_found() -> None:
    with pytest.raises(MediaNotFoundError):
        _run(RepositoryFake(), SignerFake(), uuid4(), uuid4())


def test_a_purged_file_is_not_found() -> None:
    item = record(file_deleted_at=T0)
    with pytest.raises(MediaNotFoundError):
        _run(RepositoryFake(item), SignerFake(), item.id, item.owner_user_id)


def test_an_unfinished_upload_has_no_image() -> None:
    item = record(status=MediaStatus.UPLOADING, object_key=None, width=None, height=None)
    dto = _run(RepositoryFake(item), SignerFake(), item.id, item.owner_user_id)
    assert (dto.status, dto.image) == (MediaStatus.UPLOADING, None)


def test_a_rejected_upload_shows_its_reason_and_no_image() -> None:
    item = record(
        status=MediaStatus.REJECTED,
        rejection_reason=RejectionReason.TOO_LARGE,
        object_key=None,
        width=None,
        height=None,
    )
    dto = _run(RepositoryFake(item), SignerFake(), item.id, item.owner_user_id)
    assert (dto.rejection_reason, dto.image) == (RejectionReason.TOO_LARGE, None)


@pytest.mark.parametrize("visibility", [MediaVisibility.HIDDEN, MediaVisibility.REMOVED])
def test_a_hidden_image_shows_its_visibility_to_the_owner_and_no_image(
    visibility: MediaVisibility,
) -> None:
    item = record(visibility=visibility)
    dto = _run(RepositoryFake(item), SignerFake(), item.id, item.owner_user_id)
    assert (dto.visibility, dto.image) == (visibility, None)


def test_report_evidence_gets_a_signed_url() -> None:
    item = record(purpose=ImagePurpose.REPORT_EVIDENCE, object_key="restricted/abc")
    signer = SignerFake()
    dto = _run(RepositoryFake(item), signer, item.id, item.owner_user_id)

    assert dto.image is not None
    assert dto.image.url == "https://signed.example.test/restricted/abc?ttl=300"
    assert signer.signed == [("restricted/abc", 300)]
