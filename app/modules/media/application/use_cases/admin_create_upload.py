from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.modules.media.application.dto import CreateUploadCommand, UploadReservationDto
from app.modules.media.application.operations.reserve_upload_operation import reserve_upload
from app.modules.media.domain.enums import ImagePurpose
from app.modules.media.domain.exceptions import MediaPurposeNotAllowedError
from app.modules.media.domain.interfaces.integrations import UploadUrlSigner
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository, UnitOfWork

RESERVED_ACTION = "media.place_photo.reserved"


class AdminCreateUploadUseCase:
    """`admin_media_create_upload` (media.admin.yaml; BRQ-13 S6 step 1, R6; BRQ-04 S7; D-24).

    Roles: super_admin, admin, moderator (checked by the route). Purpose `place_photo` only;
    JPEG / PNG / HEIC up to 10 MB, checked before any byte is sent. One transaction: insert the
    `uploading` row owned by the staff user, sign the PUT, record the audit entry last
    (`media.place_photo.reserved`, details = size and type), commit. One clock read per request.
    """

    def __init__(
        self,
        repository: MediaObjectRepository,
        signer: UploadUrlSigner,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        staging_prefix: str,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._signer = signer
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._staging_prefix = staging_prefix
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, command: CreateUploadCommand
    ) -> UploadReservationDto:
        if command.purpose is not ImagePurpose.PLACE_PHOTO:
            raise MediaPurposeNotAllowedError
        reservation = await reserve_upload(
            self._repository,
            self._signer,
            owner_id=principal.user_id,
            command=command,
            staging_prefix=self._staging_prefix,
            now=self._clock(),
        )
        await audit_write(
            self._audit,
            self._session,
            principal,
            action=RESERVED_ACTION,
            module="media",
            object_type="media",
            object_id=reservation.media_id,
            details=_details(command.size_bytes, command.content_type),
        )
        await self._unit_of_work.commit()
        return reservation


def _details(size_bytes: int, content_type: str) -> dict[str, object]:
    return {"size_bytes": size_bytes, "content_type": content_type}
