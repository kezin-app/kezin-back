from uuid import UUID, uuid4

from app.common.clock import Clock, utc_now
from app.modules.media.application.dto import CreateUploadCommand, UploadReservationDto
from app.modules.media.domain.entities import NewMediaObject
from app.modules.media.domain.exceptions import (
    MediaPurposeNotAllowedError,
    MediaTooLargeError,
    MediaUnsupportedFormatError,
)
from app.modules.media.domain.interfaces.integrations import UploadUrlSigner
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository, UnitOfWork
from app.modules.media.domain.rules.storage_keys import staging_key
from app.modules.media.domain.rules.upload_limits import (
    PRESIGNED_PUT_SECONDS,
    is_allowed_content_type,
    is_app_upload_purpose,
    is_within_size_limit,
)


class CreateUploadUseCase:
    """`media_create_upload` (media.yaml; BRQ-02 S9.2, S9.3, R12, R14, A14, A19, AC16; BRQ-04 R7;
    BRQ-11 S1.2, 4.7; D-24).

    Checks purpose (`place_photo` is staff only: 403 `MEDIA_PURPOSE_NOT_ALLOWED`), format (422
    `MEDIA_UNSUPPORTED_FORMAT`) and declared size (422 `MEDIA_TOO_LARGE`) before any byte is sent.
    Order: insert the `uploading` row, sign the PUT (15 minutes, bound to the content type and the
    declared length), commit. A signing failure raises `DEPENDENCY_UNAVAILABLE` and nothing is
    committed. One clock read per request.
    """

    def __init__(
        self,
        repository: MediaObjectRepository,
        signer: UploadUrlSigner,
        unit_of_work: UnitOfWork,
        staging_prefix: str,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._signer = signer
        self._unit_of_work = unit_of_work
        self._staging_prefix = staging_prefix
        self._clock = clock

    async def execute(self, user_id: UUID, command: CreateUploadCommand) -> UploadReservationDto:
        if not is_app_upload_purpose(command.purpose):
            raise MediaPurposeNotAllowedError
        if not is_allowed_content_type(command.content_type):
            raise MediaUnsupportedFormatError
        if not is_within_size_limit(command.purpose, command.size_bytes):
            raise MediaTooLargeError
        media_id = uuid4()
        key = staging_key(self._staging_prefix, media_id)
        await self._repository.add(
            NewMediaObject(
                id=media_id,
                owner_user_id=user_id,
                purpose=command.purpose,
                declared_content_type=command.content_type,
                declared_size_bytes=command.size_bytes,
                staging_key=key,
                created_at=self._clock(),
            )
        )
        target = await self._signer.sign_put(
            key,
            content_type=command.content_type,
            content_length=command.size_bytes,
            ttl_seconds=PRESIGNED_PUT_SECONDS,
        )
        await self._unit_of_work.commit()
        return UploadReservationDto(
            media_id=media_id,
            upload_url=target.url,
            upload_method=target.method,
            upload_headers=target.headers,
            upload_expires_at=target.expires_at,
        )
