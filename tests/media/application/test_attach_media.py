import asyncio
from collections.abc import Collection, Sequence
from datetime import datetime
from uuid import UUID, uuid4

import pytest

from app.common.contracts.media import (
    MediaAlreadyClaimed,
    MediaNotFound,
    MediaNotReady,
    MediaPurposeMismatch,
)
from app.modules.media.application.use_cases.attach_media import AttachMediaUseCase
from app.modules.media.application.use_cases.release_media import ReleaseMediaUseCase
from app.modules.media.application.use_cases.retain_media import RetainMediaUseCase
from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.enums import ImagePurpose, MediaStatus, MediaVisibility
from tests.media.fakes import CDN, T0, SignerFake, record


class AttachmentRepositoryFake:
    def __init__(self, *records: MediaRecord) -> None:
        self.records = {item.id: item for item in records}
        self.locked: list[list[UUID]] = []
        self.active: list[tuple[UUID, str, UUID | None]] = []
        self.elsewhere = False
        self.released: list[tuple[list[UUID], str, UUID | None]] = []
        self.retained: list[tuple[list[UUID], datetime]] = []

    async def lock_media(self, media_ids: Collection[UUID]) -> Sequence[MediaRecord]:
        found = [self.records[i] for i in sorted(media_ids) if i in self.records]
        self.locked.append([item.id for item in found])
        return found

    async def has_active_attachment_elsewhere(
        self, media_id: UUID, owner_module: str, ref_id: UUID | None
    ) -> bool:
        return self.elsewhere

    async def add_active(
        self, media_id: UUID, owner_module: str, ref_id: UUID | None, attached_at: datetime
    ) -> None:
        assert attached_at == T0
        self.active.append((media_id, owner_module, ref_id))

    async def release(
        self,
        media_ids: Collection[UUID],
        owner_module: str,
        ref_id: UUID | None,
        released_at: datetime,
    ) -> int:
        assert released_at == T0
        self.released.append((list(media_ids), owner_module, ref_id))
        return len(media_ids)

    async def retain(self, media_ids: Collection[UUID], until: datetime) -> int:
        self.retained.append((list(media_ids), until))
        return len(media_ids)


def _attach(
    repository: AttachmentRepositoryFake, owner: UUID, ids: list[UUID], purpose: str, ref=None
):  # type: ignore[no-untyped-def]
    use_case = AttachMediaUseCase(repository, SignerFake(), CDN, clock=lambda: T0)
    return asyncio.run(use_case.execute(owner, ids, purpose, "users", ref))  # type: ignore[arg-type]


def test_attach_returns_display_values_and_inserts_in_ascending_id_order() -> None:
    owner = uuid4()
    first, second = (record(owner_user_id=owner) for _ in range(2))
    repository = AttachmentRepositoryFake(first, second)
    ref = uuid4()

    values = _attach(repository, owner, [second.id, first.id], "avatar", ref)

    assert set(values) == {first.id, second.id}
    assert values[first.id].url == f"{CDN}/public/avatar/token.jpg"
    ordered = sorted([first.id, second.id])
    assert [media_id for media_id, _, _ in repository.active] == ordered
    assert repository.locked == [ordered]
    assert all(entry[1:] == ("users", ref) for entry in repository.active)


def test_an_empty_request_touches_nothing() -> None:
    repository = AttachmentRepositoryFake()
    assert _attach(repository, uuid4(), [], "avatar") == {}
    assert repository.locked == []


@pytest.mark.parametrize(
    ("overrides", "purpose", "error"),
    [
        ({"owner_user_id": uuid4()}, "avatar", MediaNotFound),
        ({"file_deleted_at": T0}, "avatar", MediaNotFound),
        ({}, "cover", MediaPurposeMismatch),
        ({"status": MediaStatus.UPLOADING, "object_key": None}, "avatar", MediaNotReady),
        ({"status": MediaStatus.REJECTED, "object_key": None}, "avatar", MediaNotReady),
        ({"visibility": MediaVisibility.HIDDEN}, "avatar", MediaNotReady),
        ({"visibility": MediaVisibility.REMOVED}, "avatar", MediaNotReady),
    ],
)
def test_attach_refuses_and_inserts_nothing(
    overrides: dict[str, object], purpose: str, error: type[Exception]
) -> None:
    owner = uuid4()
    item = record(**{"owner_user_id": owner, **overrides})
    repository = AttachmentRepositoryFake(item)

    with pytest.raises(error):
        _attach(repository, uuid4() if "owner_user_id" in overrides else owner, [item.id], purpose)

    assert repository.active == []


def test_an_unknown_id_is_not_found_and_nothing_is_attached() -> None:
    owner = uuid4()
    item = record(owner_user_id=owner)
    repository = AttachmentRepositoryFake(item)

    with pytest.raises(MediaNotFound):
        _attach(repository, owner, [item.id, uuid4()], "avatar")

    assert repository.active == []


def test_evidence_attached_elsewhere_is_claimed_and_a_signed_url_is_returned_otherwise() -> None:
    owner = uuid4()
    item = record(
        owner_user_id=owner, purpose=ImagePurpose.REPORT_EVIDENCE, object_key="restricted/e"
    )
    repository = AttachmentRepositoryFake(item)

    value = _attach(repository, owner, [item.id], "report_evidence", uuid4())[item.id]
    assert value.url == "https://signed.example.test/restricted/e?ttl=300"

    repository.elsewhere = True
    with pytest.raises(MediaAlreadyClaimed):
        _attach(repository, owner, [item.id], "report_evidence", uuid4())


def test_release_locks_existing_rows_and_skips_unknown_ids() -> None:
    item = record()
    repository = AttachmentRepositoryFake(item)
    ref = uuid4()

    asyncio.run(
        ReleaseMediaUseCase(repository, clock=lambda: T0).execute([item.id, uuid4()], "users", ref)
    )
    asyncio.run(ReleaseMediaUseCase(repository, clock=lambda: T0).execute([], "users", ref))

    assert repository.released == [([item.id], "users", ref)]


def test_retain_passes_only_existing_ids() -> None:
    item = record()
    repository = AttachmentRepositoryFake(item)

    asyncio.run(RetainMediaUseCase(repository).execute([item.id, uuid4()], T0, "appeal window"))

    assert repository.retained == [([item.id], T0)]
