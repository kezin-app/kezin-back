from datetime import datetime
from uuid import UUID, uuid4

from app.modules.media.application.dto import CreateUploadCommand, UploadReservationDto
from app.modules.media.domain.entities import NewMediaObject
from app.modules.media.domain.exceptions import MediaTooLargeError, MediaUnsupportedFormatError
from app.modules.media.domain.interfaces.integrations import UploadUrlSigner
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository
from app.modules.media.domain.rules.storage_keys import staging_key
from app.modules.media.domain.rules.upload_limits import (
    PRESIGNED_PUT_SECONDS,
    is_allowed_content_type,
    is_within_size_limit,
)


async def reserve_upload(
    repository: MediaObjectRepository,
    signer: UploadUrlSigner,
    *,
    owner_id: UUID,
    command: CreateUploadCommand,
    staging_prefix: str,
    now: datetime,
) -> UploadReservationDto:
    """Check the format (422 `MEDIA_UNSUPPORTED_FORMAT`) and the declared size (422
    `MEDIA_TOO_LARGE`), insert the `uploading` row and sign the PUT (15 minutes, bound to the
    content type and the declared length). The caller has checked the purpose and commits."""
    if not is_allowed_content_type(command.content_type):
        raise MediaUnsupportedFormatError
    if not is_within_size_limit(command.purpose, command.size_bytes):
        raise MediaTooLargeError
    media_id = uuid4()
    key = staging_key(staging_prefix, media_id)
    await repository.add(
        NewMediaObject(
            id=media_id,
            owner_user_id=owner_id,
            purpose=command.purpose,
            declared_content_type=command.content_type,
            declared_size_bytes=command.size_bytes,
            staging_key=key,
            created_at=now,
        )
    )
    target = await signer.sign_put(
        key,
        content_type=command.content_type,
        content_length=command.size_bytes,
        ttl_seconds=PRESIGNED_PUT_SECONDS,
    )
    return UploadReservationDto(
        media_id=media_id,
        upload_url=target.url,
        upload_method=target.method,
        upload_headers=target.headers,
        upload_expires_at=target.expires_at,
    )
