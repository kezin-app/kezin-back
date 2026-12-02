from dataclasses import replace
from uuid import UUID

from app.modules.media.application.dto import MediaObjectDto
from app.modules.media.application.operations.resolve_owner_image_operation import (
    resolve_owner_image,
)
from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.exceptions import MediaNotFoundError
from app.modules.media.domain.interfaces.integrations import ImageUrlSigner
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository, UnitOfWork
from app.modules.media.domain.rules.alt_text import normalize_alt_text


class UpdateAltDescriptionUseCase:
    """`media_update_alt_text` (media.yaml; BRQ-02 S9.4, R12, AC12; BRQ-04 R7).

    Stores the alt text trimmed (up to 120 characters); an empty or null value clears it. Owner
    only; another user's object and a purged file are `MEDIA_NOT_FOUND`. Locks the row, writes,
    commits.
    """

    def __init__(
        self,
        repository: MediaObjectRepository,
        signer: ImageUrlSigner,
        unit_of_work: UnitOfWork,
        cdn_base_url: str,
    ) -> None:
        self._repository = repository
        self._signer = signer
        self._unit_of_work = unit_of_work
        self._cdn_base_url = cdn_base_url

    async def execute(
        self, *, media_id: UUID, user_id: UUID, alt_text: str | None
    ) -> MediaObjectDto:
        record = await self._repository.get_owned_for_update(media_id, user_id)
        if record is None or record.file_deleted_at is not None:
            raise MediaNotFoundError
        value = normalize_alt_text(alt_text)
        await self._repository.update_alt_text(media_id, value)
        await self._unit_of_work.commit()
        return await self._dto(replace(record, alt_text=value))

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
