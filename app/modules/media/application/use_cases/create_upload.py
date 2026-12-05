from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.media.application.dto import CreateUploadCommand, UploadReservationDto
from app.modules.media.application.operations.reserve_upload_operation import reserve_upload
from app.modules.media.domain.exceptions import MediaPurposeNotAllowedError
from app.modules.media.domain.interfaces.integrations import UploadUrlSigner
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository, UnitOfWork
from app.modules.media.domain.rules.upload_limits import is_app_upload_purpose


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
        reservation = await reserve_upload(
            self._repository,
            self._signer,
            owner_id=user_id,
            command=command,
            staging_prefix=self._staging_prefix,
            now=self._clock(),
        )
        await self._unit_of_work.commit()
        return reservation
