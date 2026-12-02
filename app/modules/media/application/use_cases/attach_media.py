from collections.abc import Mapping, Sequence
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.media import (
    MediaAlreadyClaimed,
    MediaImageValue,
    MediaNotFound,
    MediaNotReady,
    MediaPurpose,
    MediaPurposeMismatch,
)
from app.modules.media.application.mappers.image_value_mapper import (
    has_stored_file,
    image_value,
    public_image_value,
)
from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.enums import ImagePurpose
from app.modules.media.domain.interfaces.integrations import ImageUrlSigner
from app.modules.media.domain.interfaces.repositories import MediaAttachmentRepository
from app.modules.media.domain.rules.state_transitions import is_displayable
from app.modules.media.domain.rules.upload_limits import is_public_purpose

EVIDENCE_URL_TTL_SECONDS = 300


class AttachMediaUseCase:
    """`MediaAttachmentService.attach` (`_ports.md`; BRQ-02 S9, A14, A21; BRQ-04 R7; BRQ-11 4.7).

    Lock order: the media rows in ascending id order (the caller locked its own entity row first).
    Every object must exist and belong to `owner_id` (else `MediaNotFound`, so another user's id is
    not revealed), match `purpose` (`MediaPurposeMismatch`) and be ready and visible
    (`MediaNotReady`). A purged file is `MediaNotFound`. Report evidence already attached to another
    reference is `MediaAlreadyClaimed`; any other purpose may have several owner references. The
    active attachment is inserted idempotently. It never commits: the caller's transaction owns the
    attachment, the lock and the rollback.
    """

    def __init__(
        self,
        repository: MediaAttachmentRepository,
        signer: ImageUrlSigner,
        cdn_base_url: str,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._signer = signer
        self._cdn_base_url = cdn_base_url
        self._clock = clock

    async def execute(
        self,
        owner_id: UUID,
        media_ids: Sequence[UUID],
        purpose: MediaPurpose,
        owner_module: str,
        ref_id: UUID | None,
    ) -> Mapping[UUID, MediaImageValue]:
        wanted = set(media_ids)
        if not wanted:
            return {}
        now = self._clock()
        records = {record.id: record for record in await self._repository.lock_media(wanted)}
        if set(records) != wanted:
            raise MediaNotFound
        ordered = [records[media_id] for media_id in sorted(wanted)]
        for record in ordered:
            await self._check(record, owner_id, ImagePurpose(purpose), owner_module, ref_id)
        for record in ordered:
            await self._repository.add_active(record.id, owner_module, ref_id, now)
        return {record.id: await self._value(record) for record in ordered}

    async def _check(
        self,
        record: MediaRecord,
        owner_id: UUID,
        purpose: ImagePurpose,
        owner_module: str,
        ref_id: UUID | None,
    ) -> None:
        if record.owner_user_id != owner_id or record.file_deleted_at is not None:
            raise MediaNotFound
        if record.purpose is not purpose:
            raise MediaPurposeMismatch
        if not is_displayable(record.status, record.visibility) or not has_stored_file(record):
            raise MediaNotReady
        if purpose is ImagePurpose.REPORT_EVIDENCE and (
            await self._repository.has_active_attachment_elsewhere(record.id, owner_module, ref_id)
        ):
            raise MediaAlreadyClaimed

    async def _value(self, record: MediaRecord) -> MediaImageValue:
        if is_public_purpose(record.purpose):
            value = public_image_value(record, self._cdn_base_url)
            assert value is not None
            return value
        assert record.object_key is not None
        url = await self._signer.sign_get(record.object_key, ttl_seconds=EVIDENCE_URL_TTL_SECONDS)
        return image_value(record, url=url)
