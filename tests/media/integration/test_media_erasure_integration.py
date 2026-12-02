"""Erasure and legal-hold release of images (media story 9; BRQ-02 S5.3, A8; adversary F9).

The producer-consumer test goes through the API, the real users erasure job and the real worker:
nothing here writes a `users.user.deleted` payload by hand. `users.legal_hold.released` has no
producer yet (epic 13), so it is delivered with the platform harness and the `_events.md` payload.
"""

import asyncio
from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import DomainEvent
from app.core import dependencies
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.outbox.store import OutboxStore
from app.modules.media.domain.rules.legal_holds import HELD_RETAIN_UNTIL
from app.modules.media.infrastructure.persistence.sqlalchemy_models import (
    MediaAttachmentModel,
    MediaObjectModel,
)
from tests.integration_helpers import run_db_operation
from tests.media.integration.test_media_schema_integration import _media
from tests.outbox_harness import OutboxHarness
from tests.sms_sign_in import discard_sms, restore_sms
from tests.users.fakes import DataExportStorageFake
from tests.users.integration.test_process_account_deletions_integration import (
    OneOpenMatter,
    _deleting_user,
    _run_job,
    _seed_legal_hold,
)

pytestmark = pytest.mark.integration

AT = datetime(2026, 11, 29, 8, 0, tzinfo=UTC)


class MemoryFiles:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    async def size_of(self, object_key: str) -> int | None:
        return len(self.objects[object_key]) if object_key in self.objects else None

    async def read(self, object_key: str, limit_bytes: int) -> bytes:
        return self.objects[object_key]

    async def write(self, object_key: str, body: bytes, content_type: str) -> None:
        self.objects[object_key] = body

    async def delete(self, object_key: str) -> None:
        self.objects.pop(object_key, None)


class MemorySource:
    def __init__(self, files: MemoryFiles) -> None:
        self.files = files

    @asynccontextmanager
    async def open(self) -> AsyncIterator[MemoryFiles]:
        yield self.files


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


@pytest.fixture()
def files(monkeypatch: pytest.MonkeyPatch) -> MemoryFiles:
    memory = MemoryFiles()
    monkeypatch.setattr(dependencies, "get_worker_media_file_source", lambda: MemorySource(memory))
    monkeypatch.setattr(dependencies, "get_worker_object_storage", lambda: DataExportStorageFake())
    return memory


def _seed_media(
    memory: MemoryFiles, owner: UUID, *, attach: str | None = None, **overrides: Any
) -> UUID:
    key = f"public/avatar/{uuid4().hex}.jpg"
    media = _media(
        owner_user_id=owner,
        status="ready",
        object_key=key,
        staging_key=f"staging/{uuid4().hex}",
        stored_content_type="image/jpeg",
        width=40,
        height=30,
        ready_at=AT,
        **overrides,
    )
    memory.objects[key] = b"image"
    media_id = media.id

    async def command(session: AsyncSession) -> None:
        session.add(media)
        await session.flush()
        if attach is not None:
            session.add(
                MediaAttachmentModel(
                    id=uuid4(),
                    media_id=media_id,
                    owner_module=attach,
                    ref_id=owner if attach == "users" else uuid4(),
                    attached_at=AT,
                )
            )
        await session.commit()

    run_db_operation(command)
    return media_id


def _row(media_id: UUID) -> MediaObjectModel:
    async def read(session: AsyncSession) -> MediaObjectModel:
        return (
            await session.execute(select(MediaObjectModel).where(MediaObjectModel.id == media_id))
        ).scalar_one()

    return run_db_operation(read)


def _active_modules(media_id: UUID) -> set[str]:
    async def read(session: AsyncSession) -> set[str]:
        rows = await session.execute(
            select(MediaAttachmentModel.owner_module).where(
                MediaAttachmentModel.media_id == media_id,
                MediaAttachmentModel.released_at.is_(None),
            )
        )
        return set(rows.scalars())

    return run_db_operation(read)


def test_the_real_erasure_job_releases_and_purges_the_users_images(
    client: TestClient, integration_settings: Any, files: MemoryFiles
) -> None:
    user = _deleting_user(client, integration_settings)
    avatar = _seed_media(files, user.id, attach="users")
    upload = _seed_media(files, user.id)
    on_event = _seed_media(files, user.id, attach="events")
    stranger = _seed_media(files, uuid4(), attach="users")

    _run_job(integration_settings)

    assert _row(avatar).file_deleted_at is not None and _active_modules(avatar) == set()
    assert _row(upload).file_deleted_at is not None
    assert _row(on_event).file_deleted_at is None and _active_modules(on_event) == {"events"}
    assert _row(stranger).file_deleted_at is None and _active_modules(stranger) == {"users"}
    assert set(files.objects) == {_row(on_event).object_key, _row(stranger).object_key}


def test_held_images_keep_their_files_until_the_hold_is_released(
    client: TestClient, integration_settings: Any, files: MemoryFiles
) -> None:
    user = _deleting_user(client, integration_settings)
    held = _seed_media(files, user.id, attach="users")
    plain = _seed_media(files, user.id)
    hold_id = _seed_legal_hold(user.id, module="media", object_type="media", object_ids=[held])

    _run_job(integration_settings)

    # Only the listed image keeps its file (with the hold marker); the attachment is released.
    assert _row(held).file_deleted_at is None and _row(held).retain_until == HELD_RETAIN_UNTIL
    assert _active_modules(held) == set()
    assert _row(plain).file_deleted_at is not None

    _deliver_hold_release(
        integration_settings,
        DomainEvent(
            name="users.legal_hold.released",
            aggregate_id=uuid4(),
            payload={
                "hold_id": hold_id,
                "user_id": user.id,
                "module": "media",
                "object_type": "media",
                "object_ids": [held],
                "released_at": AT,
            },
        ),
    )

    assert _row(held).file_deleted_at is not None and _row(held).retain_until is None
    assert files.objects == {}


def test_a_media_scope_without_ids_holds_every_image_of_the_user(
    client: TestClient,
    integration_settings: Any,
    files: MemoryFiles,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.common.contracts.open_matters import OpenMatter

    user = _deleting_user(client, integration_settings)
    first = _seed_media(files, user.id, attach="users")
    second = _seed_media(files, user.id)
    matter = OpenMatter(case_id=uuid4(), module="media", object_type="media", object_ids=())
    monkeypatch.setattr(
        dependencies, "get_worker_open_matters_reader", lambda: OneOpenMatter(user.id, matter)
    )

    _run_job(integration_settings)

    for media_id in (first, second):
        assert _row(media_id).file_deleted_at is None
        assert _row(media_id).retain_until == HELD_RETAIN_UNTIL
    assert len(files.objects) == 2


def _deliver_hold_release(settings: Any, event: DomainEvent) -> None:
    async def scenario() -> None:
        async with OutboxHarness(
            settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            async with harness.session_maker() as session:
                await OutboxStore(session, build_event_registry()).emit(event)
                await session.commit()
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())


def test_a_released_hold_of_another_module_changes_nothing(
    integration_settings: Any, files: MemoryFiles
) -> None:
    user = uuid4()
    media = _seed_media(files, user, retain_until=HELD_RETAIN_UNTIL)

    _deliver_hold_release(
        integration_settings,
        DomainEvent(
            name="users.legal_hold.released",
            aggregate_id=uuid4(),
            payload={
                "hold_id": uuid4(),
                "user_id": user,
                "module": "chats",
                "object_type": "message",
                "object_ids": [],
                "released_at": AT,
            },
        ),
    )

    assert _row(media).retain_until == HELD_RETAIN_UNTIL and _row(media).file_deleted_at is None
