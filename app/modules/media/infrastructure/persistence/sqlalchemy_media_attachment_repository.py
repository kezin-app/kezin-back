from collections.abc import Collection, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.interfaces.repositories import MediaAttachmentRepository
from app.modules.media.infrastructure.persistence.sqlalchemy_media_object_repository import (
    RECORD_COLUMNS,
    record_from_row,
)
from app.modules.media.infrastructure.persistence.sqlalchemy_models import (
    MediaAttachmentModel,
    MediaObjectModel,
)


def _same_ref(ref_id: UUID | None) -> ColumnElement[bool]:
    if ref_id is None:
        return MediaAttachmentModel.ref_id.is_(None)
    return MediaAttachmentModel.ref_id == ref_id


class SqlAlchemyMediaAttachmentRepository(MediaAttachmentRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def has_active_attachment(self, media_id: UUID) -> bool:
        result = await self._session.execute(
            select(MediaAttachmentModel.id)
            .where(
                MediaAttachmentModel.media_id == media_id,
                MediaAttachmentModel.released_at.is_(None),
            )
            .limit(1)
        )
        return result.first() is not None

    async def lock_media(self, media_ids: Collection[UUID]) -> Sequence[MediaRecord]:
        if not media_ids:
            return []
        result = await self._session.execute(
            select(*RECORD_COLUMNS)
            .where(MediaObjectModel.id.in_(set(media_ids)))
            .order_by(MediaObjectModel.id)
            .with_for_update()
        )
        return [record_from_row(row) for row in result.all()]

    async def has_active_attachment_elsewhere(
        self, media_id: UUID, owner_module: str, ref_id: UUID | None
    ) -> bool:
        same = and_(MediaAttachmentModel.owner_module == owner_module, _same_ref(ref_id))
        result = await self._session.execute(
            select(MediaAttachmentModel.id)
            .where(
                MediaAttachmentModel.media_id == media_id,
                MediaAttachmentModel.released_at.is_(None),
                ~same,
            )
            .limit(1)
        )
        return result.first() is not None

    async def add_active(
        self, media_id: UUID, owner_module: str, ref_id: UUID | None, attached_at: datetime
    ) -> None:
        statement = (
            insert(MediaAttachmentModel)
            .values(
                media_id=media_id,
                owner_module=owner_module,
                ref_id=ref_id,
                attached_at=attached_at,
            )
            .on_conflict_do_nothing(
                index_elements=["media_id", "owner_module", "ref_id"],
                index_where=text("released_at IS NULL"),
            )
        )
        await self._session.execute(statement)

    async def release(
        self,
        media_ids: Collection[UUID],
        owner_module: str,
        ref_id: UUID | None,
        released_at: datetime,
    ) -> int:
        if not media_ids:
            return 0
        result = await self._session.execute(
            update(MediaAttachmentModel)
            .where(
                MediaAttachmentModel.media_id.in_(set(media_ids)),
                MediaAttachmentModel.owner_module == owner_module,
                _same_ref(ref_id),
                MediaAttachmentModel.released_at.is_(None),
            )
            .values(released_at=released_at)
        )
        return int(result.rowcount)  # type: ignore[attr-defined]

    async def release_module(
        self, media_ids: Collection[UUID], owner_module: str, released_at: datetime
    ) -> int:
        if not media_ids:
            return 0
        result = await self._session.execute(
            update(MediaAttachmentModel)
            .where(
                MediaAttachmentModel.media_id.in_(set(media_ids)),
                MediaAttachmentModel.owner_module == owner_module,
                MediaAttachmentModel.released_at.is_(None),
            )
            .values(released_at=released_at)
        )
        return int(result.rowcount)  # type: ignore[attr-defined]

    async def clear_retention(self, media_ids: Collection[UUID]) -> int:
        if not media_ids:
            return 0
        result = await self._session.execute(
            update(MediaObjectModel)
            .where(
                MediaObjectModel.id.in_(set(media_ids)), MediaObjectModel.retain_until.is_not(None)
            )
            .values(retain_until=None)
        )
        return int(result.rowcount)  # type: ignore[attr-defined]

    async def retain(self, media_ids: Collection[UUID], until: datetime) -> int:
        if not media_ids:
            return 0
        result = await self._session.execute(
            update(MediaObjectModel)
            .where(
                MediaObjectModel.id.in_(set(media_ids)),
                or_(MediaObjectModel.retain_until.is_(None), MediaObjectModel.retain_until < until),
            )
            .values(retain_until=until)
        )
        return int(result.rowcount)  # type: ignore[attr-defined]
