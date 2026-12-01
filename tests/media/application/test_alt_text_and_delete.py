import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.media.application.use_cases.delete_media import DeleteMediaUseCase
from app.modules.media.application.use_cases.update_alt_description import (
    UpdateAltDescriptionUseCase,
)
from app.modules.media.domain.exceptions import MediaInUseError, MediaNotFoundError
from tests.media.application.test_attach_media import AttachmentRepositoryFake
from tests.media.fakes import CDN, T0, SignerFake, record


class OwnedRepository:
    def __init__(self, row) -> None:  # type: ignore[no-untyped-def]
        self.row = row
        self.alt: list[str | None] = []
        self.deleted_at: list[object] = []

    async def get_owned_for_update(self, media_id, owner_id):  # type: ignore[no-untyped-def]
        row = self.row
        return row if row.id == media_id and row.owner_user_id == owner_id else None

    async def update_alt_text(self, media_id, alt_text):  # type: ignore[no-untyped-def]
        self.alt.append(alt_text)

    async def mark_file_deleted(self, media_id, deleted_at):  # type: ignore[no-untyped-def]
        self.deleted_at.append(deleted_at)


class Commits:
    def __init__(self, steps: list[str]) -> None:
        self.steps = steps

    async def commit(self) -> None:
        self.steps.append("commit")


class Files:
    def __init__(self, steps: list[str], *, failing: bool = False) -> None:
        self.steps = steps
        self.failing = failing

    async def delete(self, object_key: str) -> None:
        self.steps.append(f"delete:{object_key}")
        if self.failing:
            raise DependencyUnavailableError("s3")


def _alt(row, text):  # type: ignore[no-untyped-def]
    repository, steps = OwnedRepository(row), []
    use_case = UpdateAltDescriptionUseCase(repository, SignerFake(), Commits(steps), CDN)
    return repository, asyncio.run(
        use_case.execute(media_id=row.id, user_id=row.owner_user_id, alt_text=text)
    )


def test_alt_text_is_trimmed_stored_and_returned() -> None:
    row = record(alt_text=None)

    repository, dto = _alt(row, "  A cat on a sofa ")

    assert repository.alt == ["A cat on a sofa"]
    assert dto.image is not None and dto.image.alt_text == "A cat on a sofa"


@pytest.mark.parametrize("text", [None, "", "   "])
def test_an_empty_or_null_text_clears_it(text: str | None) -> None:
    repository, dto = _alt(record(), text)

    assert repository.alt == [None]
    assert dto.image is not None and dto.image.alt_text is None


@pytest.mark.parametrize("overrides", [{"owner_user_id": uuid4()}, {"file_deleted_at": T0}])
def test_alt_text_of_another_users_or_a_purged_object_is_not_found(
    overrides: dict[str, object],
) -> None:
    row = record(**overrides)
    use_case = UpdateAltDescriptionUseCase(OwnedRepository(row), SignerFake(), Commits([]), CDN)
    user_id = uuid4() if "owner_user_id" in overrides else row.owner_user_id

    with pytest.raises(MediaNotFoundError):
        asyncio.run(use_case.execute(media_id=row.id, user_id=user_id, alt_text="x"))


def _delete(row, *, active: bool = False, failing: bool = False, user=None):  # type: ignore[no-untyped-def]
    steps: list[str] = []
    repository = OwnedRepository(row)
    attachments = AttachmentRepositoryFake()
    attachments.has_active_attachment = lambda media_id: _async(active)  # type: ignore[method-assign, assignment]
    use_case = DeleteMediaUseCase(
        repository, attachments, Files(steps, failing=failing), Commits(steps), clock=lambda: T0
    )
    asyncio.run(use_case.execute(media_id=row.id, user_id=user or row.owner_user_id))
    return repository, steps


async def _async(value: bool) -> bool:
    return value


def test_an_unused_object_is_marked_then_its_files_are_deleted_after_the_commit() -> None:
    row = record(object_key="public/avatar/t.jpg", staging_key="staging/m")

    repository, steps = _delete(row)

    assert repository.deleted_at == [T0]
    assert steps == ["commit", "delete:public/avatar/t.jpg", "delete:staging/m"]


def test_an_abandoned_upload_without_a_processed_file_deletes_only_the_staging_file() -> None:
    row = record(object_key=None, width=None, height=None, staging_key="staging/m")
    _, steps = _delete(row)
    assert steps == ["commit", "delete:staging/m"]


def test_an_attached_object_is_in_use() -> None:
    with pytest.raises(MediaInUseError):
        _delete(record(), active=True)


def test_a_retained_object_is_in_use_until_the_retention_ends() -> None:
    with pytest.raises(MediaInUseError):
        _delete(record(retain_until=T0 + timedelta(days=1)))
    _delete(record(retain_until=T0 - timedelta(days=1)))


def test_another_users_and_a_discarded_object_are_not_found() -> None:
    with pytest.raises(MediaNotFoundError):
        _delete(record(), user=uuid4())
    with pytest.raises(MediaNotFoundError):
        _delete(record(file_deleted_at=T0))


def test_a_failed_file_delete_does_not_fail_the_request() -> None:
    repository, steps = _delete(record(staging_key="staging/m"), failing=True)
    assert repository.deleted_at == [T0] and steps[0] == "commit"
