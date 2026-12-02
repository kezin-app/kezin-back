"""Jobs media declares (media.md §7). The composition root builds them with their repositories
and `app/worker.py` registers them."""

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.common.clock import Clock, utc_now
from app.common.events.jobs import JobDefinition
from app.modules.media.application.use_cases.move_media_file import MoveMediaFileUseCase
from app.modules.media.application.use_cases.purge_abandoned_upload import (
    PurgeAbandonedUploadUseCase,
)
from app.modules.media.application.use_cases.purge_orphan import PurgeOrphanUseCase
from app.modules.media.application.use_cases.purge_removed import PurgeRemovedUseCase
from app.modules.media.domain.interfaces.integrations import (
    CdnPurger,
    MediaFileStorageSource,
)
from app.modules.media.domain.interfaces.repositories import (
    MediaObjectRepository,
    MediaPurgeRepository,
    UnitOfWork,
)
from app.modules.media.domain.rules.moderation_targets import RESTRICT_FILE_JOB_NAME

PURGE_ABANDONED_UPLOADS_JOB_NAME: Final = "media.purge_abandoned_uploads"
# Hourly, at minute 10 (media.md §7).
PURGE_ABANDONED_UPLOADS_CRON: Final = "10 * * * *"
PURGE_ORPHANS_JOB_NAME: Final = "media.purge_orphans"
# Hourly, at minute 20.
PURGE_ORPHANS_CRON: Final = "20 * * * *"
PURGE_REMOVED_JOB_NAME: Final = "media.purge_removed"
# Daily at 22:00 UTC, 03:00 in Asia/Almaty (UTC+5 all year).
PURGE_REMOVED_CRON: Final = "0 22 * * *"
ABANDONED_AFTER: Final = timedelta(hours=1)
ORPHAN_AFTER: Final = timedelta(hours=24)
BATCH_LIMIT: Final = 500

logger = logging.getLogger(__name__)


def restrict_file_job(
    *,
    media_for: Callable[[AsyncSession], MediaObjectRepository],
    unit_of_work_for: Callable[[AsyncSession], UnitOfWork],
    storage: MediaFileStorageSource,
    purger: CdnPurger,
    public_prefix: str,
    restricted_prefix: str,
) -> JobDefinition:
    """`media.restrict_file`: requested by the hide and restore handlers, never scheduled. It
    re-reads the visibility when it fires and opens one store client per run."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        media_id = UUID(str(args["media_id"]))
        mode = str(args["mode"])
        async with storage.open() as files:
            moved = await MoveMediaFileUseCase(
                media_for(session),
                files,
                purger,
                unit_of_work_for(session),
                public_prefix=public_prefix,
                restricted_prefix=restricted_prefix,
            ).execute(media_id, mode)
        logger.info("media_restrict_file_ran media_id=%s mode=%s moved=%s", media_id, mode, moved)

    return JobDefinition(name=RESTRICT_FILE_JOB_NAME, handler=run)


def _run_clock(clock: Clock, args: Mapping[str, Any]) -> Clock:
    """A periodic run uses its scheduled tick, so a retry uses the same cutoff."""
    tick = args.get("timestamp")
    if tick is None:
        return clock
    at = datetime.fromtimestamp(int(tick), tz=UTC)
    return lambda: at


async def _for_each(
    session: AsyncSession,
    job_name: str,
    candidates: Sequence[UUID],
    handle: Callable[[AsyncSession, UUID], Awaitable[bool]],
) -> None:
    """Every candidate in a session of its own, committed on its own: one failing file never
    undoes another, and the next run retries it."""
    engine = session.bind
    if not isinstance(engine, AsyncEngine):
        raise RuntimeError(f"{job_name} needs a session bound to an engine")
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    purged = failed = 0
    for media_id in candidates:
        try:
            async with session_maker() as item_session:
                done = await handle(item_session, media_id)
                await item_session.commit()
            purged += 1 if done else 0
        except Exception:
            failed += 1
            logger.exception("%s_item_failed media_id=%s", job_name.replace(".", "_"), media_id)
    logger.info(
        "%s_ran candidates=%s purged=%s failed=%s",
        job_name.replace(".", "_"),
        len(candidates),
        purged,
        failed,
    )


def purge_abandoned_uploads_job(
    *,
    purge_for: Callable[[AsyncSession], MediaPurgeRepository],
    media_for: Callable[[AsyncSession], MediaObjectRepository],
    storage: MediaFileStorageSource,
    clock: Clock = utc_now,
) -> JobDefinition:
    """`media.purge_abandoned_uploads`: `uploading` older than one hour, staging object and row."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        before = _run_clock(clock, args)() - ABANDONED_AFTER
        candidates = await purge_for(session).find_abandoned(before, BATCH_LIMIT)
        async with storage.open() as files:

            async def handle(item: AsyncSession, media_id: UUID) -> bool:
                return await PurgeAbandonedUploadUseCase(
                    media_for(item), purge_for(item), files
                ).execute(media_id, before)

            await _for_each(session, PURGE_ABANDONED_UPLOADS_JOB_NAME, candidates, handle)

    return JobDefinition(
        name=PURGE_ABANDONED_UPLOADS_JOB_NAME, handler=run, cron=PURGE_ABANDONED_UPLOADS_CRON
    )


def purge_orphans_job(
    *,
    purge_for: Callable[[AsyncSession], MediaPurgeRepository],
    media_for: Callable[[AsyncSession], MediaObjectRepository],
    storage: MediaFileStorageSource,
    clock: Clock = utc_now,
) -> JobDefinition:
    """`media.purge_orphans`: unattached images 24 hours after the later of ready and last
    release, so a removed avatar stays restorable for Undo (BRQ-02 A21)."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        now = _run_clock(clock, args)()
        orphan_before = now - ORPHAN_AFTER
        candidates = await purge_for(session).find_orphans(now, orphan_before, BATCH_LIMIT)
        async with storage.open() as files:

            async def handle(item: AsyncSession, media_id: UUID) -> bool:
                return await PurgeOrphanUseCase(media_for(item), purge_for(item), files).execute(
                    media_id, now, orphan_before
                )

            await _for_each(session, PURGE_ORPHANS_JOB_NAME, candidates, handle)

    return JobDefinition(name=PURGE_ORPHANS_JOB_NAME, handler=run, cron=PURGE_ORPHANS_CRON)


def purge_removed_job(
    *,
    purge_for: Callable[[AsyncSession], MediaPurgeRepository],
    media_for: Callable[[AsyncSession], MediaObjectRepository],
    storage: MediaFileStorageSource,
    clock: Clock = utc_now,
) -> JobDefinition:
    """`media.purge_removed`: removed images, and hidden ones past their retention."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        now = _run_clock(clock, args)()
        candidates = await purge_for(session).find_removed(now, BATCH_LIMIT)
        async with storage.open() as files:

            async def handle(item: AsyncSession, media_id: UUID) -> bool:
                return await PurgeRemovedUseCase(media_for(item), purge_for(item), files).execute(
                    media_id, now
                )

            await _for_each(session, PURGE_REMOVED_JOB_NAME, candidates, handle)

    return JobDefinition(name=PURGE_REMOVED_JOB_NAME, handler=run, cron=PURGE_REMOVED_CRON)
