import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.media.application.dto import CreateUploadCommand
from app.modules.media.application.use_cases.create_upload import CreateUploadUseCase
from app.modules.media.domain.entities import NewMediaObject, UploadTarget
from app.modules.media.domain.enums import ImagePurpose
from app.modules.media.domain.exceptions import (
    MediaPurposeNotAllowedError,
    MediaTooLargeError,
    MediaUnsupportedFormatError,
)
from tests.media.fakes import T0

MB = 1024 * 1024


class AddingRepository:
    def __init__(self) -> None:
        self.added: list[NewMediaObject] = []

    async def add(self, media: NewMediaObject) -> None:
        self.added.append(media)


class RecordingSigner:
    def __init__(self, *, failing: bool = False) -> None:
        self.failing = failing
        self.calls: list[tuple[str, str, int, int]] = []

    async def sign_put(
        self, object_key: str, *, content_type: str, content_length: int, ttl_seconds: int
    ) -> UploadTarget:
        if self.failing:
            raise DependencyUnavailableError("s3")
        self.calls.append((object_key, content_type, content_length, ttl_seconds))
        return UploadTarget(
            url=f"https://store.example.test/{object_key}",
            method="PUT",
            headers={"Content-Type": content_type, "Content-Length": str(content_length)},
            expires_at=datetime(2026, 11, 29, 8, 15, tzinfo=UTC),
        )


class Commits:
    def __init__(self) -> None:
        self.count = 0

    async def commit(self) -> None:
        self.count += 1


def _use_case(
    signer: RecordingSigner | None = None,
) -> tuple[CreateUploadUseCase, AddingRepository, RecordingSigner, Commits]:
    repository, commits = AddingRepository(), Commits()
    signer = signer or RecordingSigner()
    use_case = CreateUploadUseCase(repository, signer, commits, "staging", clock=lambda: T0)
    return use_case, repository, signer, commits


def _run(use_case: CreateUploadUseCase, user_id: UUID, command: CreateUploadCommand):  # type: ignore[no-untyped-def]
    return asyncio.run(use_case.execute(user_id, command))


def test_a_reservation_inserts_signs_and_commits() -> None:
    use_case, repository, signer, commits = _use_case()
    user_id = uuid4()

    result = _run(use_case, user_id, CreateUploadCommand(ImagePurpose.AVATAR, "image/heic", MB))

    (added,) = repository.added
    assert added.id == result.media_id
    assert (added.owner_user_id, added.purpose, added.created_at) == (
        user_id,
        ImagePurpose.AVATAR,
        T0,
    )
    assert added.staging_key == f"staging/{result.media_id}"
    assert signer.calls == [(added.staging_key, "image/heic", MB, 900)]
    assert commits.count == 1
    assert (result.upload_method, dict(result.upload_headers)) == (
        "PUT",
        {"Content-Type": "image/heic", "Content-Length": str(MB)},
    )


@pytest.mark.parametrize("size", [10 * MB, 1])
def test_the_limits_are_inclusive(size: int) -> None:
    use_case, repository, _, _ = _use_case()
    _run(use_case, uuid4(), CreateUploadCommand(ImagePurpose.EVENT_PHOTO, "image/png", size))
    assert len(repository.added) == 1


@pytest.mark.parametrize(
    ("purpose", "content_type", "size", "error"),
    [
        (ImagePurpose.AVATAR, "image/jpeg", 12 * MB, MediaTooLargeError),
        (ImagePurpose.REPORT_EVIDENCE, "image/jpeg", 5 * MB + 1, MediaTooLargeError),
        (ImagePurpose.AVATAR, "image/gif", MB, MediaUnsupportedFormatError),
        (ImagePurpose.PLACE_PHOTO, "image/jpeg", MB, MediaPurposeNotAllowedError),
    ],
)
def test_a_refused_reservation_writes_and_signs_nothing(
    purpose: ImagePurpose, content_type: str, size: int, error: type[Exception]
) -> None:
    use_case, repository, signer, commits = _use_case()

    with pytest.raises(error):
        _run(use_case, uuid4(), CreateUploadCommand(purpose, content_type, size))

    assert repository.added == [] and signer.calls == [] and commits.count == 0


def test_a_signing_failure_commits_nothing() -> None:
    use_case, _, _, commits = _use_case(RecordingSigner(failing=True))

    with pytest.raises(DependencyUnavailableError):
        _run(use_case, uuid4(), CreateUploadCommand(ImagePurpose.COVER, "image/jpeg", MB))

    assert commits.count == 0
