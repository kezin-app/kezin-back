from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.modules.media.domain.interfaces.repositories import MediaPurgeRepository
from app.modules.media.infrastructure.persistence.sqlalchemy_models import (
    MediaAttachmentModel,
    MediaObjectModel,
)

_ACTIVE_ATTACHMENT = exists().where(
    MediaAttachmentModel.media_id == MediaObjectModel.id,
    MediaAttachmentModel.released_at.is_(None),
)
_LAST_RELEASE = (
    select(func.max(MediaAttachmentModel.released_at))
    .where(MediaAttachmentModel.media_id == MediaObjectModel.id)
    .scalar_subquery()
)


def _only(media_id: UUID | None) -> ColumnElement[bool]:
    return (
        MediaObjectModel.id == media_id
        if media_id is not None
        else MediaObjectModel.id.is_not(None)
    )


class SqlAlchemyMediaPurgeRepository(MediaPurgeRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_abandoned(
        self, before: datetime, limit: int, media_id: UUID | None = None
    ) -> Sequence[UUID]:
        result = await self._session.execute(
            select(MediaObjectModel.id)
            .where(
                MediaObjectModel.status == "uploading",
                MediaObjectModel.created_at < before,
                _only(media_id),
            )
            .order_by(MediaObjectModel.created_at)
            .limit(limit)
        )
        return list(result.scalars())

    async def find_orphans(
        self, now: datetime, orphan_before: datetime, limit: int, media_id: UUID | None = None
    ) -> Sequence[UUID]:
        orphan_clock = func.greatest(
            MediaObjectModel.ready_at, func.coalesce(_LAST_RELEASE, MediaObjectModel.ready_at)
        )
        result = await self._session.execute(
            select(MediaObjectModel.id)
            .where(
                MediaObjectModel.status == "ready",
                MediaObjectModel.visibility == "visible",
                MediaObjectModel.file_deleted_at.is_(None),
                or_(MediaObjectModel.retain_until.is_(None), MediaObjectModel.retain_until <= now),
                ~_ACTIVE_ATTACHMENT,
                orphan_clock < orphan_before,
                _only(media_id),
            )
            .order_by(MediaObjectModel.ready_at)
            .limit(limit)
        )
        return list(result.scalars())

    async def find_removed(
        self, now: datetime, limit: int, media_id: UUID | None = None
    ) -> Sequence[UUID]:
        result = await self._session.execute(
            select(MediaObjectModel.id)
            .where(
                MediaObjectModel.file_deleted_at.is_(None),
                or_(
                    MediaObjectModel.visibility == "removed",
                    and_(
                        MediaObjectModel.visibility == "hidden",
                        MediaObjectModel.retain_until < now,
                    ),
                ),
                ~_ACTIVE_ATTACHMENT,
                _only(media_id),
            )
            .order_by(MediaObjectModel.created_at)
            .limit(limit)
        )
        return list(result.scalars())

    async def delete_row(self, media_id: UUID) -> None:
        await self._session.execute(
            delete(MediaObjectModel).where(
                MediaObjectModel.id == media_id, MediaObjectModel.status == "uploading"
            )
        )
