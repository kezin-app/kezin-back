from uuid import UUID

from app.common.contracts.media import MediaImageValue
from app.modules.media.application.dto import MediaObjectDto
from app.modules.media.application.mappers.image_value_mapper import (
    has_stored_file,
    image_value,
    public_image_value,
)
from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.exceptions import MediaNotFoundError
from app.modules.media.domain.interfaces.integrations import ImageUrlSigner
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository
from app.modules.media.domain.rules.state_transitions import is_displayable
from app.modules.media.domain.rules.upload_limits import is_public_purpose

OWN_IMAGE_TTL_SECONDS = 300


class GetMediaUseCase:
    """`media_get_media` (media.yaml; BRQ-02 S9.3, A16; BRQ-11 A12).

    The owner sees processing state and moderation visibility of an own object. `image` is set
    only while the image is ready and visible; a private purpose (report evidence) gets a
    short-lived signed URL. Another user's object and a purged file are `MEDIA_NOT_FOUND`.
    """

    def __init__(
        self, repository: MediaObjectRepository, signer: ImageUrlSigner, cdn_base_url: str
    ) -> None:
        self._repository = repository
        self._signer = signer
        self._cdn_base_url = cdn_base_url

    async def execute(self, *, media_id: UUID, user_id: UUID) -> MediaObjectDto:
        record = await self._repository.get_owned(media_id, user_id)
        if record is None or record.file_deleted_at is not None:
            raise MediaNotFoundError
        return MediaObjectDto(
            media_id=record.id,
            purpose=record.purpose,
            status=record.status,
            rejection_reason=record.rejection_reason,
            visibility=record.visibility,
            image=await self._image(record),
            created_at=record.created_at,
        )

    async def _image(self, record: MediaRecord) -> MediaImageValue | None:
        if not is_displayable(record.status, record.visibility) or not has_stored_file(record):
            return None
        if is_public_purpose(record.purpose):
            return public_image_value(record, self._cdn_base_url)
        assert record.object_key is not None
        url = await self._signer.sign_get(record.object_key, ttl_seconds=OWN_IMAGE_TTL_SECONDS)
        return image_value(record, url=url)
