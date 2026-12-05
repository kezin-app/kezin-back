from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.core.database import UnitOfWork
from app.modules.legal_documents.application.operations.load_admin_version_operation import (
    load_admin_version,
)
from app.modules.legal_documents.domain.entities import AdminVersionDetailRecord
from app.modules.legal_documents.domain.exceptions import (
    LegalDocumentNotDraftError,
    LegalDocumentNotFoundError,
)
from app.modules.legal_documents.domain.interfaces.repositories import (
    LegalDocumentAdminRepository,
)


class UpdateDraftTextsUseCase:
    """`admin_legal_documents_update_text` (BRQ-14 S2 step 2, R4, 4.3, 4.7; BRQ-13 R6).

    Design notes: the clock is read once, after the row lock. Order: lock the version row `FOR UPDATE`
    (`LEGAL_DOCUMENT_NOT_FOUND`), refuse anything but a draft (`LEGAL_DOCUMENT_NOT_DRAFT`), upsert
    the text of the language (its `document_id` is kept on a rewrite), audit last, commit. The
    audit entry names the version and the language, never the title, summary or body. kk and ru
    are authoritative, en a courtesy text; any of the three may be written.
    """

    def __init__(
        self,
        repository: LegalDocumentAdminRepository,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self,
        principal: StaffPrincipal,
        version_id: UUID,
        *,
        language: str,
        title: str,
        summary: str,
        body: str,
    ) -> AdminVersionDetailRecord:
        try:
            version = await self._repository.lock_version(version_id)
            now = self._clock()
            if version is None:
                raise LegalDocumentNotFoundError()
            if version.status != "draft":
                raise LegalDocumentNotDraftError()
            await self._repository.upsert_text(
                version_id,
                language=language,
                title=title,
                summary=summary,
                body=body,
                updated_at=now,
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="legal_documents.version.text_updated",
                module="legal_documents",
                object_type="legal_document_version",
                object_id=version_id,
                details={
                    "document_type": version.document_type,
                    "version": version.version,
                    "language": language,
                    "status": version.status,
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return await load_admin_version(self._repository, version_id)
