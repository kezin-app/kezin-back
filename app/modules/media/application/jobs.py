"""Jobs media declares (media.md §7). The composition root builds them with their repositories
and `app/worker.py` registers them."""

import logging
from collections.abc import Callable, Mapping
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.jobs import JobDefinition
from app.modules.media.application.use_cases.move_media_file import MoveMediaFileUseCase
from app.modules.media.domain.interfaces.integrations import CdnPurger, MediaFileStorageSource
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository, UnitOfWork
from app.modules.media.domain.rules.moderation_targets import RESTRICT_FILE_JOB_NAME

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
