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
    LegalDocumentVersionExistsError,
    LegalDocumentVersionNotIncreasingError,
)
from app.modules.legal_documents.domain.interfaces.repositories import (
    LegalDocumentAdminRepository,
)
from app.modules.legal_documents.domain.rules.lifecycle import is_increasing, is_same_version


class CreateVersionUseCase:
    """`admin_legal_documents_create_version` (BRQ-14 4.6 Draft, 4.7; BRQ-13 R6).

    Design notes: the clock is read once, after the lock. Order: take the type's advisory lock (so
    two staff cannot claim the same number), read every version number of the type, refuse
    `LEGAL_DOCUMENT_VERSION_EXISTS` (equal by number: `1.00` is `1.0`) then `LEGAL_DOCUMENT_VERSION_NOT_INCREASING` (drafts count),
    insert the draft with `created_by` from the principal, audit last, commit. No texts yet; no
    event.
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
        *,
        document_type: str,
        version: str,
        requires_reconsent: bool,
    ) -> AdminVersionDetailRecord:
        try:
            await self._repository.lock_document_type(document_type)
            now = self._clock()
            existing = await self._repository.list_version_numbers(document_type)
            if is_same_version(version, existing):
                raise LegalDocumentVersionExistsError()
            if not is_increasing(version, existing):
                raise LegalDocumentVersionNotIncreasingError()
            version_id = await self._repository.insert_draft(
                document_type=document_type,
                version=version,
                requires_reconsent=requires_reconsent,
                created_by=principal.user_id,
                created_at=now,
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="legal_documents.version.created",
                module="legal_documents",
                object_type="legal_document_version",
                object_id=version_id,
                details={
                    "document_type": document_type,
                    "version": version,
                    "status": "draft",
                    "requires_reconsent": requires_reconsent,
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return await load_admin_version(self._repository, version_id)
