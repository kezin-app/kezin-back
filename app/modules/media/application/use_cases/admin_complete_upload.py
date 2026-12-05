from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.modules.media.application.dto import MediaObjectDto
from app.modules.media.application.use_cases.complete_upload import CompleteUploadUseCase
from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.enums import ImagePurpose

COMPLETED_ACTION = "media.place_photo.completed"


class AdminCompleteUploadUseCase:
    """`admin_media_complete_upload` (media.admin.yaml; BRQ-13 S6 step 1, R6; D-24).

    Roles: super_admin, admin, moderator (checked by the route); only the uploader, and only a
    `place_photo` row (anything else is `MEDIA_NOT_FOUND`). The same checks and processing as
    the app (`CompleteUploadUseCase`). Both outcomes, ready and rejected, record
    `media.place_photo.completed` in the transaction that commits them (details = declared size
    and stored type, null for a rejection). A ready object is returned unchanged with no new
    entry (idempotent).
    """

    def __init__(
        self,
        complete: CompleteUploadUseCase,
        audit: AdminAuditContext,
        session: AsyncSession,
    ) -> None:
        self._complete = complete
        self._audit = audit
        self._session = session

    async def execute(self, principal: StaffPrincipal, media_id: UUID) -> MediaObjectDto:
        async def record_completion(record: MediaRecord, content_type: str | None) -> None:
            await audit_write(
                self._audit,
                self._session,
                principal,
                action=COMPLETED_ACTION,
                module="media",
                object_type="media",
                object_id=record.id,
                details={
                    "size_bytes": record.declared_size_bytes,
                    "content_type": content_type,
                },
            )

        return await self._complete.execute(
            media_id=media_id,
            user_id=principal.user_id,
            purpose=ImagePurpose.PLACE_PHOTO,
            before_commit=record_completion,
        )
