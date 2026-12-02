"""The purge jobs over PostgreSQL (media.md §7): every candidate query, the re-check in the
deleting statement, the 24-hour Undo window and the real worker."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core import dependencies
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.jobs import defer_job_now
from app.modules.media.application.jobs import (
    PURGE_ABANDONED_UPLOADS_JOB_NAME,
    PURGE_ORPHANS_JOB_NAME,
    PURGE_REMOVED_JOB_NAME,
    purge_abandoned_uploads_job,
    purge_orphans_job,
    purge_removed_job,
)
from app.modules.media.domain.rules.legal_holds import HELD_RETAIN_UNTIL
from app.modules.media.infrastructure.persistence.sqlalchemy_media_attachment_repository import (
    SqlAlchemyMediaAttachmentRepository,
)
from app.modules.media.infrastructure.persistence.sqlalchemy_media_object_repository import (
    SqlAlchemyMediaObjectRepository,
)
from app.modules.media.infrastructure.persistence.sqlalchemy_media_purge_repository import (
    SqlAlchemyMediaPurgeRepository,
)
from app.modules.media.infrastructure.persistence.sqlalchemy_models import (
    MediaAttachmentModel,
    MediaObjectModel,
)
from app.modules.media.public.attachment_service import MediaAttachmentService
from tests.media.integration.test_media_schema_integration import _media
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


class MemoryFiles:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    async def delete(self, object_key: str) -> None:
        self.objects.pop(object_key, None)


class MemorySource:
    def __init__(self, files: MemoryFiles) -> None:
        self.files = files

    @asynccontextmanager
    async def open(self) -> AsyncIterator[MemoryFiles]:
        yield self.files


def _ready(files: MemoryFiles, **overrides: Any) -> MediaObjectModel:
    key = f"public/avatar/{uuid4().hex}.jpg"
    fields: dict[str, Any] = {
        "owner_user_id": uuid4(),
        "status": "ready",
        "object_key": key,
        "stored_content_type": "image/jpeg",
        "width": 40,
        "height": 30,
        "ready_at": NOW - timedelta(days=3),
    }
    fields.update(overrides)
    media = _media(**fields)
    media.staging_key = f"staging/{media.id}"
    files.objects[key] = b"x"
    return media


def _run(maker: async_sessionmaker[AsyncSession], scenario: Any) -> Any:
    async def runner() -> Any:
        engine = create_async_engine(maker.kw["bind"].url, poolclass=NullPool)
        try:
            return await scenario(engine)
        finally:
            await engine.dispose()

    return asyncio.run(runner())


async def _seed(engine: Any, *rows: object) -> None:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        for row in rows:
            session.add(row)
            await session.flush()
        await session.commit()


async def _row(engine: Any, media_id: UUID) -> MediaObjectModel | None:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        return (
            await session.execute(select(MediaObjectModel).where(MediaObjectModel.id == media_id))
        ).scalar_one_or_none()


def _attachment(
    media: MediaObjectModel, *, released_at: datetime | None = None
) -> MediaAttachmentModel:
    return MediaAttachmentModel(
        id=uuid4(),
        media_id=media.id,
        owner_module="users",
        ref_id=uuid4(),
        attached_at=NOW - timedelta(days=3),
        released_at=released_at,
    )


def _job(factory: Any, files: MemoryFiles, at: datetime) -> Any:
    return factory(
        purge_for=SqlAlchemyMediaPurgeRepository,
        media_for=SqlAlchemyMediaObjectRepository,
        storage=MemorySource(files),
        clock=lambda: at,
    )


async def _run_job(engine: Any, job: Any) -> None:
    async with AsyncSession(engine) as session:
        await job.handler(session, {})
        await session.commit()


def test_abandoned_uploads_are_deleted_after_one_hour_with_their_staging_file(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    files = MemoryFiles()
    old = _media(created_at=NOW - timedelta(hours=2))
    fresh = _media(created_at=NOW - timedelta(minutes=30))
    ready = _ready(files, created_at=NOW - timedelta(hours=5))
    for item in (old, fresh):
        item.staging_key = f"staging/{item.id}"
        files.objects[item.staging_key] = b"x"

    async def scenario(engine: Any) -> tuple[Any, ...]:
        await _seed(engine, old, fresh, ready)
        await _run_job(engine, _job(purge_abandoned_uploads_job, files, NOW))
        return (
            await _row(engine, old.id),
            await _row(engine, fresh.id),
            await _row(engine, ready.id),
        )

    old_row, fresh_row, ready_row = _run(integration_session_maker, scenario)

    assert old_row is None and fresh_row is not None and ready_row is not None
    assert f"staging/{old.id}" not in files.objects and f"staging/{fresh.id}" in files.objects


def test_an_orphan_survives_23_hours_after_release_and_is_purged_after_24(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    files = MemoryFiles()
    released_at = NOW
    avatar = _ready(files, ready_at=NOW - timedelta(days=30))  # uploaded long ago, removed just now

    async def scenario(engine: Any) -> tuple[Any, ...]:
        await _seed(engine, avatar, _attachment(avatar, released_at=released_at))
        await _run_job(engine, _job(purge_orphans_job, files, released_at + timedelta(hours=23)))
        after_23 = (await _row(engine, avatar.id)).file_deleted_at, dict(files.objects)  # type: ignore[union-attr]
        await _run_job(engine, _job(purge_orphans_job, files, released_at + timedelta(hours=25)))
        return after_23, (await _row(engine, avatar.id)).file_deleted_at, dict(files.objects)  # type: ignore[union-attr]

    (deleted_23, files_23), deleted_25, files_25 = _run(integration_session_maker, scenario)

    assert deleted_23 is None and avatar.object_key in files_23
    assert deleted_25 == released_at + timedelta(hours=25) and files_25 == {}


def test_an_orphan_with_no_release_counts_from_ready_and_the_job_skips_everything_else(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    files = MemoryFiles()
    old_orphan = _ready(files)
    fresh_orphan = _ready(files, ready_at=NOW - timedelta(hours=2))
    attached = _ready(files)
    retained = _ready(files, retain_until=NOW + timedelta(days=2))
    held = _ready(files, retain_until=HELD_RETAIN_UNTIL)
    hidden = _ready(files, visibility="hidden")
    uploading = _media(owner_user_id=uuid4())

    async def scenario(engine: Any) -> dict[str, Any]:
        await _seed(
            engine,
            old_orphan,
            fresh_orphan,
            attached,
            retained,
            held,
            hidden,
            uploading,
            _attachment(attached),
        )
        await _run_job(engine, _job(purge_orphans_job, files, NOW))
        names = {
            "old": old_orphan,
            "fresh": fresh_orphan,
            "attached": attached,
            "retained": retained,
            "held": held,
            "hidden": hidden,
        }
        return {name: (await _row(engine, m.id)).file_deleted_at for name, m in names.items()}  # type: ignore[union-attr]

    deleted = _run(integration_session_maker, scenario)

    assert deleted["old"] == NOW
    assert all(
        deleted[name] is None for name in ("fresh", "attached", "retained", "held", "hidden")
    )


def test_removed_and_expired_hidden_images_lose_their_files_in_the_daily_job(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    files = MemoryFiles()
    removed = _ready(files, visibility="removed", retain_until=NOW - timedelta(days=1))
    expired_hidden = _ready(files, visibility="hidden", retain_until=NOW - timedelta(minutes=1))
    in_window = _ready(files, visibility="hidden", retain_until=NOW + timedelta(days=3))
    no_window = _ready(files, visibility="hidden")
    attached = _ready(files, visibility="removed")
    visible = _ready(files)

    async def scenario(engine: Any) -> dict[str, Any]:
        await _seed(
            engine,
            removed,
            expired_hidden,
            in_window,
            no_window,
            attached,
            visible,
            _attachment(attached),
        )
        await _run_job(engine, _job(purge_removed_job, files, NOW))
        names = {
            "removed": removed,
            "expired": expired_hidden,
            "window": in_window,
            "none": no_window,
            "attached": attached,
            "visible": visible,
        }
        return {name: (await _row(engine, m.id)).file_deleted_at for name, m in names.items()}  # type: ignore[union-attr]

    deleted = _run(integration_session_maker, scenario)

    assert deleted["removed"] == NOW and deleted["expired"] == NOW
    assert all(deleted[name] is None for name in ("window", "none", "attached", "visible"))


def test_a_candidate_attached_between_the_list_and_the_delete_is_kept(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    files = MemoryFiles()
    media = _ready(files)

    async def scenario(engine: Any) -> tuple[Any, Any]:
        await _seed(engine, media)
        async with AsyncSession(engine) as listing:
            candidates = await SqlAlchemyMediaPurgeRepository(listing).find_orphans(
                NOW, NOW - timedelta(hours=24), 10
            )
        assert candidates == [media.id]
        # The owner attaches the image after the job listed it.
        async with AsyncSession(engine) as session:
            service = MediaAttachmentService(
                repository_for=SqlAlchemyMediaAttachmentRepository,
                signer=None,  # type: ignore[arg-type]
                cdn_base_url="https://cdn.example.test",
                clock=lambda: NOW,
            )
            await service.attach(
                session, media.owner_user_id, [media.id], "avatar", "users", uuid4()
            )
            await session.commit()
        await _run_job(engine, _job(purge_orphans_job, files, NOW))
        return (await _row(engine, media.id)).file_deleted_at, dict(files.objects)  # type: ignore[union-attr]

    deleted_at, objects = _run(integration_session_maker, scenario)

    assert deleted_at is None and media.object_key in objects


def test_the_worker_runs_each_job_once_and_registers_the_schedules(
    integration_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = MemoryFiles()
    monkeypatch.setattr(dependencies, "get_worker_media_file_source", lambda: MemorySource(files))
    long_ago = datetime.now(UTC) - timedelta(days=5)
    abandoned = _media(created_at=long_ago)
    abandoned.staging_key = f"staging/{abandoned.id}"
    orphan = _ready(files, ready_at=long_ago)
    removed = _ready(files, visibility="removed")

    async def seed() -> None:
        engine = create_async_engine(dependencies.get_settings().database_url, poolclass=NullPool)
        try:
            await _seed(engine, abandoned, orphan, removed)
        finally:
            await engine.dispose()

    asyncio.run(seed())

    async def scenario() -> list[Any]:
        async with OutboxHarness(
            integration_settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            for name in (
                PURGE_ABANDONED_UPLOADS_JOB_NAME,
                PURGE_ORPHANS_JOB_NAME,
                PURGE_REMOVED_JOB_NAME,
            ):
                await defer_job_now(harness.runtime.job_app, harness.jobs, name)
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0
            engine = create_async_engine(integration_settings.database_url, poolclass=NullPool)
            try:
                return [
                    await _row(engine, abandoned.id),
                    (await _row(engine, orphan.id)),
                    (await _row(engine, removed.id)),
                ]
            finally:
                await engine.dispose()

    abandoned_row, orphan_row, removed_row = asyncio.run(scenario())

    assert abandoned_row is None
    assert orphan_row is not None and orphan_row.file_deleted_at is not None
    assert removed_row is not None and removed_row.file_deleted_at is not None
    assert files.objects == {}
