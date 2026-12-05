from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.core.database import UnitOfWork
from app.modules.legal_documents.application.operations.load_admin_version_operation import (
    load_admin_version,
)
from app.modules.legal_documents.domain.entities import AdminVersionDetailRecord, VersionRow
from app.modules.legal_documents.domain.events import document_took_effect_event
from app.modules.legal_documents.domain.exceptions import (
    LegalDocumentNotDraftError,
    LegalDocumentNotFirstVersionError,
    LegalDocumentNotFoundError,
    LegalDocumentTextsMissingError,
)
from app.modules.legal_documents.domain.interfaces.repositories import (
    LegalDocumentAdminRepository,
)
from app.modules.legal_documents.domain.rules.lifecycle import has_authoritative_texts


class PublishVersionUseCase:
    """`admin_legal_documents_publish_version` (BRQ-14 4.6, 4.3; Decision D-25; BRQ-13 R6).

    Design notes: the clock is read once, after the locks, and is the effective date. Lock order as announce: the
    version row `FOR UPDATE`, the type's advisory lock, then the type's `effective` and
    `announced` rows in ascending version order. Checks in the contract's order:
    `LEGAL_DOCUMENT_NOT_FOUND`, `LEGAL_DOCUMENT_NOT_DRAFT`, `LEGAL_DOCUMENT_NOT_FIRST_VERSION`
    (the type has an effective or announced version; D-E6-6), `LEGAL_DOCUMENT_TEXTS_MISSING`
    (kk and ru). Writes: status `effective` with `effective_at = now`, then
    `legal_documents.document.took_effect` v1 with `superseded_version = null` (users resets C5
    consents when `requires_reconsent`), audit last, commit. `requires_reconsent` is the draft's.
    """

    def __init__(
        self,
        repository: LegalDocumentAdminRepository,
        outbox: EventOutbox,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, version_id: UUID
    ) -> AdminVersionDetailRecord:
        try:
            version = await self._repository.lock_version(version_id)
            if version is None:
                raise LegalDocumentNotFoundError()
            if version.status != "draft":
                raise LegalDocumentNotDraftError()
            await self._repository.lock_document_type(version.document_type)
            if await self._repository.lock_live_versions(version.document_type):
                raise LegalDocumentNotFirstVersionError()
            now = self._clock()
            if not has_authoritative_texts(version.languages):
                raise LegalDocumentTextsMissingError()
            await self._repository.publish(version_id, effective_at=now)
            await self._outbox.emit(
                document_took_effect_event(
                    VersionRow(
                        id=version_id,
                        document_type=version.document_type,
                        version=version.version,
                        status="effective",
                        requires_reconsent=version.requires_reconsent,
                        effective_at=now,
                    ),
                    effective_at=now,
                    superseded_version=None,
                )
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="legal_documents.version.published",
                module="legal_documents",
                object_type="legal_document_version",
                object_id=version_id,
                details={
                    "document_type": version.document_type,
                    "version": version.version,
                    "status": "effective",
                    "requires_reconsent": version.requires_reconsent,
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return await load_admin_version(self._repository, version_id)
