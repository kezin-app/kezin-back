from collections.abc import Collection, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.media.domain.entities import MediaRecord, NewMediaObject, ProcessedImage
from app.modules.media.domain.enums import (
    ImagePurpose,
    MediaStatus,
    MediaVisibility,
    RejectionReason,
)
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository
from app.modules.media.domain.rules.legal_holds import HELD_RETAIN_UNTIL
from app.modules.media.infrastructure.persistence.sqlalchemy_models import MediaObjectModel

RECORD_COLUMNS = (
    MediaObjectModel.id,
    MediaObjectModel.owner_user_id,
    MediaObjectModel.purpose,
    MediaObjectModel.status,
    MediaObjectModel.rejection_reason,
    MediaObjectModel.visibility,
    MediaObjectModel.alt_text,
    MediaObjectModel.object_key,
    MediaObjectModel.width,
    MediaObjectModel.height,
    MediaObjectModel.created_at,
    MediaObjectModel.file_deleted_at,
    MediaObjectModel.staging_key,
    MediaObjectModel.declared_size_bytes,
    MediaObjectModel.retain_until,
    MediaObjectModel.hidden_by_action_id,
    MediaObjectModel.stored_content_type,
)


def record_from_row(row: object) -> MediaRecord:
    values = row._mapping  # type: ignore[attr-defined]
    return MediaRecord(
        id=values["id"],
        owner_user_id=values["owner_user_id"],
        purpose=ImagePurpose(values["purpose"]),
        status=MediaStatus(values["status"]),
        rejection_reason=(
            None
            if values["rejection_reason"] is None
            else RejectionReason(values["rejection_reason"])
        ),
        visibility=MediaVisibility(values["visibility"]),
        alt_text=values["alt_text"],
        object_key=values["object_key"],
        width=values["width"],
        height=values["height"],
        created_at=values["created_at"],
        file_deleted_at=values["file_deleted_at"],
        staging_key=values["staging_key"],
        declared_size_bytes=values["declared_size_bytes"],
        retain_until=values["retain_until"],
        hidden_by_action_id=values["hidden_by_action_id"],
        stored_content_type=values["stored_content_type"],
    )


class SqlAlchemyMediaObjectRepository(MediaObjectRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_owned(self, media_id: UUID, owner_id: UUID) -> MediaRecord | None:
        result = await self._session.execute(
            select(*RECORD_COLUMNS).where(
                MediaObjectModel.id == media_id, MediaObjectModel.owner_user_id == owner_id
            )
        )
        row = result.first()
        return None if row is None else record_from_row(row)

    async def list_by_ids(self, media_ids: Collection[UUID]) -> Sequence[MediaRecord]:
        if not media_ids:
            return []
        result = await self._session.execute(
            select(*RECORD_COLUMNS).where(MediaObjectModel.id.in_(set(media_ids)))
        )
        return [record_from_row(row) for row in result.all()]

    async def add(self, media: NewMediaObject) -> None:
        self._session.add(
            MediaObjectModel(
                id=media.id,
                owner_user_id=media.owner_user_id,
                purpose=media.purpose.value,
                declared_content_type=media.declared_content_type,
                declared_size_bytes=media.declared_size_bytes,
                staging_key=media.staging_key,
                created_at=media.created_at,
            )
        )
        await self._session.flush()

    async def get_owned_for_update(self, media_id: UUID, owner_id: UUID) -> MediaRecord | None:
        result = await self._session.execute(
            select(*RECORD_COLUMNS)
            .where(MediaObjectModel.id == media_id, MediaObjectModel.owner_user_id == owner_id)
            .with_for_update()
        )
        row = result.first()
        return None if row is None else record_from_row(row)

    async def mark_ready(
        self, media_id: UUID, *, image: ProcessedImage, object_key: str, ready_at: datetime
    ) -> None:
        await self._session.execute(
            update(MediaObjectModel)
            .where(MediaObjectModel.id == media_id, MediaObjectModel.status == "uploading")
            .values(
                status="ready",
                stored_content_type=image.content_type,
                size_bytes=len(image.body),
                width=image.width,
                height=image.height,
                sha256=image.sha256,
                object_key=object_key,
                ready_at=ready_at,
            )
        )

    async def mark_rejected(self, media_id: UUID, reason: RejectionReason) -> None:
        await self._session.execute(
            update(MediaObjectModel)
            .where(MediaObjectModel.id == media_id, MediaObjectModel.status == "uploading")
            .values(status="rejected", rejection_reason=reason.value)
        )

    async def update_alt_text(self, media_id: UUID, alt_text: str | None) -> None:
        await self._session.execute(
            update(MediaObjectModel)
            .where(MediaObjectModel.id == media_id)
            .values(alt_text=alt_text)
        )

    async def mark_file_deleted(self, media_id: UUID, deleted_at: datetime) -> None:
        await self._session.execute(
            update(MediaObjectModel)
            .where(MediaObjectModel.id == media_id, MediaObjectModel.file_deleted_at.is_(None))
            .values(file_deleted_at=deleted_at)
        )

    async def get_for_update(self, media_id: UUID) -> MediaRecord | None:
        result = await self._session.execute(
            select(*RECORD_COLUMNS).where(MediaObjectModel.id == media_id).with_for_update()
        )
        row = result.first()
        return None if row is None else record_from_row(row)

    async def mark_hidden(
        self, media_id: UUID, *, action_id: UUID, hidden_at: datetime, retain_until: datetime | None
    ) -> None:
        values: dict[str, object] = {
            "visibility": "hidden",
            "hidden_at": hidden_at,
            "hidden_by_action_id": action_id,
        }
        if retain_until is not None:
            values["retain_until"] = func.greatest(
                func.coalesce(MediaObjectModel.retain_until, retain_until), retain_until
            )
        await self._session.execute(
            update(MediaObjectModel)
            .where(MediaObjectModel.id == media_id, MediaObjectModel.visibility == "visible")
            .values(**values)
        )

    async def mark_visible(self, media_id: UUID) -> None:
        await self._session.execute(
            update(MediaObjectModel)
            .where(MediaObjectModel.id == media_id, MediaObjectModel.visibility == "hidden")
            .values(visibility="visible", hidden_at=None, hidden_by_action_id=None)
        )

    async def mark_removed(self, media_id: UUID) -> None:
        await self._session.execute(
            update(MediaObjectModel)
            .where(MediaObjectModel.id == media_id, MediaObjectModel.visibility == "hidden")
            .values(visibility="removed")
        )

    async def set_object_key(self, media_id: UUID, object_key: str) -> None:
        await self._session.execute(
            update(MediaObjectModel)
            .where(MediaObjectModel.id == media_id)
            .values(object_key=object_key)
        )

    async def lock_owned(self, owner_id: UUID) -> Sequence[MediaRecord]:
        result = await self._session.execute(
            select(*RECORD_COLUMNS)
            .where(MediaObjectModel.owner_user_id == owner_id)
            .order_by(MediaObjectModel.id)
            .with_for_update()
        )
        return [record_from_row(row) for row in result.all()]

    async def hold(self, media_ids: Collection[UUID]) -> None:
        if not media_ids:
            return
        await self._session.execute(
            update(MediaObjectModel)
            .where(MediaObjectModel.id.in_(set(media_ids)))
            .values(retain_until=HELD_RETAIN_UNTIL)
        )

    async def release_hold(self, media_ids: Collection[UUID]) -> None:
        if not media_ids:
            return
        await self._session.execute(
            update(MediaObjectModel)
            .where(
                MediaObjectModel.id.in_(set(media_ids)),
                MediaObjectModel.retain_until == HELD_RETAIN_UNTIL,
            )
            .values(retain_until=None)
        )
