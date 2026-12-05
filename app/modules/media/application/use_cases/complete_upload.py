import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import datetime
from typing import NoReturn
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.common.exceptions.base import ApplicationError
from app.modules.media.application.dto import MediaObjectDto
from app.modules.media.application.operations.resolve_owner_image_operation import (
    resolve_owner_image,
)
from app.modules.media.domain.entities import MediaRecord, ProcessedImage
from app.modules.media.domain.enums import ImagePurpose, MediaStatus, RejectionReason
from app.modules.media.domain.events import media_rejected_event
from app.modules.media.domain.exceptions import (
    MediaNotFoundError,
    MediaTooLargeError,
    MediaUnreadableError,
    MediaUnsupportedFormatError,
    MediaUploadMissingError,
    UnreadableImage,
    UnsupportedImageFormat,
)
from app.modules.media.domain.interfaces.integrations import (
    ImageProcessor,
    ImageUrlSigner,
    MediaFileStorage,
)
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository, UnitOfWork
from app.modules.media.domain.rules.storage_keys import new_unique_name, processed_key
from app.modules.media.domain.rules.upload_limits import max_size_bytes

logger = logging.getLogger(__name__)

BeforeCommit = Callable[[MediaRecord, str | None], Awaitable[None]]
"""Called with the row and the stored content type (None for a rejection) right before the
commit that records the outcome, in the same transaction (the admin route audits here)."""

_REJECTION_ERRORS: dict[RejectionReason, type[ApplicationError]] = {
    RejectionReason.TOO_LARGE: MediaTooLargeError,
    RejectionReason.UNSUPPORTED_FORMAT: MediaUnsupportedFormatError,
    RejectionReason.UNREADABLE: MediaUnreadableError,
}


class CompleteUploadUseCase:
    """`media_complete_upload` (media.yaml; BRQ-02 S9.3, A14, A19, R12, AC16; BRQ-04 R7; BRQ-11
    4.7; BRQ-14 R8; D-24).

    Order: lock the own row (`FOR UPDATE`); a ready object is returned unchanged, a rejected
    one is `MEDIA_NOT_FOUND`. HEAD the staging object (absent: 409 `MEDIA_UPLOAD_MISSING`, the
    row stays `uploading`). A real size over the limit, a file that is not JPEG, PNG or HEIC by
    its bytes, or one that cannot be decoded is a rejection: the row becomes `rejected` with its
    reason and `media.media.rejected` is emitted in the same transaction, which is COMMITTED
    before the 422 is raised, so the state survives the error response. Processing (decode,
    orientation, metadata strip, re-encode, HEIC to JPEG) runs off the event loop. The processed
    file is written before the commit and deleted again when the commit fails; the staging
    object is deleted after the commit, and a failed delete is left to the purge job. One clock
    read per request.

    `purpose` limits the call to rows of that purpose (another purpose is `MEDIA_NOT_FOUND`);
    `before_commit` runs last before each outcome's commit. Both serve the admin route.
    """

    def __init__(
        self,
        repository: MediaObjectRepository,
        files: MediaFileStorage,
        processor: ImageProcessor,
        signer: ImageUrlSigner,
        outbox: EventOutbox,
        unit_of_work: UnitOfWork,
        *,
        public_prefix: str,
        restricted_prefix: str,
        cdn_base_url: str,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._files = files
        self._processor = processor
        self._signer = signer
        self._outbox = outbox
        self._unit_of_work = unit_of_work
        self._public_prefix = public_prefix
        self._restricted_prefix = restricted_prefix
        self._cdn_base_url = cdn_base_url
        self._clock = clock

    async def execute(
        self,
        *,
        media_id: UUID,
        user_id: UUID,
        purpose: ImagePurpose | None = None,
        before_commit: BeforeCommit | None = None,
    ) -> MediaObjectDto:
        now = self._clock()
        record = await self._repository.get_owned_for_update(media_id, user_id)
        if record is None or record.file_deleted_at is not None:
            raise MediaNotFoundError
        if purpose is not None and record.purpose is not purpose:
            raise MediaNotFoundError
        if record.status is MediaStatus.READY:
            return await self._dto(record)
        if record.status is MediaStatus.REJECTED:
            raise MediaNotFoundError
        size = await self._files.size_of(record.staging_key)
        if size is None:
            raise MediaUploadMissingError
        limit = max_size_bytes(record.purpose)
        if size > limit:
            await self._reject(record, RejectionReason.TOO_LARGE, before_commit)
        data = await self._read_staged(record, limit)
        try:
            image = await asyncio.to_thread(self._processor.process, data)
        except UnsupportedImageFormat:
            await self._reject(record, RejectionReason.UNSUPPORTED_FORMAT, before_commit)
        except UnreadableImage:
            await self._reject(record, RejectionReason.UNREADABLE, before_commit)
        return await self._accept(record, image, now, before_commit)

    async def _read_staged(self, record: MediaRecord, limit: int) -> bytes:
        """The staged bytes, never more than one byte over the limit."""
        return await self._files.read(record.staging_key, limit + 1)

    async def _accept(
        self,
        record: MediaRecord,
        image: ProcessedImage,
        now: datetime,
        before_commit: BeforeCommit | None,
    ) -> MediaObjectDto:
        key = processed_key(
            purpose=record.purpose,
            media_id=record.id,
            stored_content_type=image.content_type,
            public_prefix=self._public_prefix,
            restricted_prefix=self._restricted_prefix,
            unique_name=new_unique_name(),
        )
        await self._files.write(key, image.body, image.content_type)
        try:
            await self._repository.mark_ready(record.id, image=image, object_key=key, ready_at=now)
            if before_commit is not None:
                await before_commit(record, image.content_type)
            await self._unit_of_work.commit()
        except BaseException:
            await self._delete_quietly(key)
            raise
        await self._delete_quietly(record.staging_key)
        ready = replace(
            record,
            status=MediaStatus.READY,
            object_key=key,
            width=image.width,
            height=image.height,
            rejection_reason=None,
        )
        return await self._dto(ready)

    async def _reject(
        self,
        record: MediaRecord,
        reason: RejectionReason,
        before_commit: BeforeCommit | None,
    ) -> NoReturn:
        """Record the rejection, commit it, then raise the matching 422 (never returns)."""
        await self._repository.mark_rejected(record.id, reason)
        await self._outbox.emit(
            media_rejected_event(record.id, record.owner_user_id, record.purpose, reason)
        )
        if before_commit is not None:
            await before_commit(record, None)
        await self._unit_of_work.commit()
        await self._delete_quietly(record.staging_key)
        raise _REJECTION_ERRORS[reason]

    async def _delete_quietly(self, key: str) -> None:
        try:
            await self._files.delete(key)
        except ApplicationError:
            logger.warning("media_file_delete_failed")

    async def _dto(self, record: MediaRecord) -> MediaObjectDto:
        return MediaObjectDto(
            media_id=record.id,
            purpose=record.purpose,
            status=record.status,
            rejection_reason=record.rejection_reason,
            visibility=record.visibility,
            image=await resolve_owner_image(record, self._signer, self._cdn_base_url),
            created_at=record.created_at,
        )
