import asyncio
from collections.abc import Collection, Sequence
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from app.modules.media.application.dto import EraseUserMedia, ReleaseMediaHold
from app.modules.media.application.use_cases.erase_user_media import EraseUserMediaUseCase
from app.modules.media.application.use_cases.release_media_hold import ReleaseMediaHoldUseCase
from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.enums import MediaVisibility
from app.modules.media.domain.rules.legal_holds import HELD_RETAIN_UNTIL
from tests.media.application.test_attach_media import AttachmentRepositoryFake
from tests.media.fakes import T0, record


class Objects:
    def __init__(self, *rows: MediaRecord) -> None:
        self.rows = list(rows)
        self.deleted: list[UUID] = []
        self.held: list[UUID] = []
        self.released_holds: list[UUID] = []

    async def lock_owned(self, owner_id: UUID) -> Sequence[MediaRecord]:
        return [r for r in sorted(self.rows, key=lambda r: r.id) if r.owner_user_id == owner_id]

    async def hold(self, media_ids: Collection[UUID]) -> None:
        self.held.extend(media_ids)

    async def release_hold(self, media_ids: Collection[UUID]) -> None:
        self.released_holds.extend(media_ids)

    async def mark_file_deleted(self, media_id: UUID, deleted_at: datetime) -> None:
        assert deleted_at == T0
        self.deleted.append(media_id)


class Attachments(AttachmentRepositoryFake):
    def __init__(self, *, attached: Collection[UUID] = ()) -> None:
        super().__init__()
        self.attached = set(attached)
        self.released_users: list[list[UUID]] = []

    async def has_active_attachment(self, media_id: UUID) -> bool:
        return media_id in self.attached

    async def release_module(
        self, media_ids: Collection[UUID], owner_module: str, released_at: datetime
    ) -> int:
        assert owner_module == "users"
        self.released_users.append(list(media_ids))
        return len(media_ids)


class Files:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    async def delete(self, object_key: str) -> None:
        self.deleted.append(object_key)


def _erase(user: UUID, objects: Objects, attachments: Attachments, **held: object):  # type: ignore[no-untyped-def]
    files = Files()
    command = EraseUserMedia(user, held.get("ids", frozenset()), held.get("all", False))  # type: ignore[arg-type]
    count = asyncio.run(
        EraseUserMediaUseCase(objects, attachments, files, clock=lambda: T0).execute(command)  # type: ignore[arg-type]
    )
    return count, files


def test_unheld_unattached_images_are_discarded_and_users_attachments_released() -> None:
    user = uuid4()
    avatar, upload = (
        record(owner_user_id=user, object_key="public/avatar/a.jpg", staging_key="staging/a"),
        record(owner_user_id=user, object_key=None, staging_key="staging/u"),
    )
    objects, attachments = Objects(avatar, upload), Attachments()

    count, files = _erase(user, objects, attachments)

    assert count == 2 and sorted(objects.deleted) == sorted([avatar.id, upload.id])
    assert attachments.released_users == [sorted([avatar.id, upload.id])]
    assert sorted(files.deleted) == ["public/avatar/a.jpg", "staging/a", "staging/u"]


def test_held_retained_attached_elsewhere_and_gone_images_are_kept() -> None:
    user = uuid4()
    held, retained, elsewhere, gone = (record(owner_user_id=user) for _ in range(4))
    retained = record(owner_user_id=user, retain_until=T0 + timedelta(days=1))
    gone = record(owner_user_id=user, file_deleted_at=T0)
    objects = Objects(held, retained, elsewhere, gone)

    count, files = _erase(
        user, objects, Attachments(attached=[elsewhere.id]), ids=frozenset({held.id})
    )

    assert count == 0 and objects.deleted == [] and files.deleted == []
    assert objects.held == [held.id]


def test_a_media_scope_without_ids_holds_everything() -> None:
    user = uuid4()
    rows = [record(owner_user_id=user) for _ in range(2)]
    objects = Objects(*rows)

    count, _ = _erase(user, objects, Attachments(), all=True)

    assert count == 0 and sorted(objects.held) == sorted(r.id for r in rows)


def test_another_users_images_are_not_touched() -> None:
    user, stranger = uuid4(), uuid4()
    objects = Objects(record(owner_user_id=stranger))

    count, _ = _erase(user, objects, Attachments())

    assert count == 0 and objects.deleted == []


def _release(user: UUID, objects: Objects, attachments: Attachments, command: ReleaseMediaHold):  # type: ignore[no-untyped-def]
    files = Files()
    count = asyncio.run(
        ReleaseMediaHoldUseCase(objects, attachments, files, clock=lambda: T0).execute(command)  # type: ignore[arg-type]
    )
    return count, files


def test_a_released_hold_clears_the_marker_and_discards_the_unused_image() -> None:
    user = uuid4()
    held = record(
        owner_user_id=user, retain_until=HELD_RETAIN_UNTIL, object_key="public/avatar/h.jpg"
    )
    other = record(owner_user_id=user, retain_until=HELD_RETAIN_UNTIL)
    objects = Objects(held, other)

    count, files = _release(
        user, objects, Attachments(), ReleaseMediaHold(user, frozenset({held.id}), False)
    )

    assert count == 1 and objects.released_holds == [held.id] and objects.deleted == [held.id]
    assert "public/avatar/h.jpg" in files.deleted


def test_a_released_hold_keeps_what_another_module_attaches_or_moderation_holds() -> None:
    user = uuid4()
    attached = record(owner_user_id=user, retain_until=HELD_RETAIN_UNTIL)
    hidden = record(
        owner_user_id=user, retain_until=HELD_RETAIN_UNTIL, visibility=MediaVisibility.HIDDEN
    )
    retained = record(owner_user_id=user, retain_until=T0 + timedelta(days=5))
    objects = Objects(attached, hidden, retained)

    count, _ = _release(
        user,
        objects,
        Attachments(attached=[attached.id]),
        ReleaseMediaHold(user, frozenset(), True),
    )

    assert count == 0 and objects.deleted == []
    assert sorted(objects.released_holds) == sorted([attached.id, hidden.id, retained.id])


def test_a_released_hold_for_an_already_discarded_image_does_nothing() -> None:
    user = uuid4()
    gone = record(owner_user_id=user, file_deleted_at=T0)
    objects = Objects(gone)

    count, _ = _release(
        user, objects, Attachments(), ReleaseMediaHold(user, frozenset({gone.id}), False)
    )

    assert count == 0 and objects.released_holds == []
