from uuid import UUID

from app.modules.media.application.dto import MediaObjectDto
from app.modules.media.application.operations.resolve_owner_image_operation import (
    resolve_owner_image,
)
from app.modules.media.domain.exceptions import MediaNotFoundError
from app.modules.media.domain.interfaces.integrations import ImageUrlSigner
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository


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
            image=await resolve_owner_image(record, self._signer, self._cdn_base_url),
            created_at=record.created_at,
        )
