from datetime import datetime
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
from app.modules.legal_documents.domain.entities import AdminVersionDetailRecord
from app.modules.legal_documents.domain.events import document_published_event
from app.modules.legal_documents.domain.exceptions import (
    LegalDocumentAlreadyAnnouncedError,
    LegalDocumentNotDraftError,
    LegalDocumentNotFoundError,
    LegalDocumentNoticeTooShortError,
    LegalDocumentTextsMissingError,
    LegalDocumentVersionNotIncreasingError,
)
from app.modules.legal_documents.domain.interfaces.repositories import (
    LegalDocumentAdminRepository,
)
from app.modules.legal_documents.domain.rules.lifecycle import (
    has_authoritative_texts,
    is_increasing,
    notice_is_long_enough,
)


class AnnounceVersionUseCase:
    """`admin_legal_documents_announce_version` (BRQ-14 A3, 4.6 Draft -> Announced, 4.3; BRQ-01
    A22; BRQ-13 R6).

    Design notes: the clock is read once, after the locks; the notice is judged against that
    instant. Lock order:
    the version row `FOR UPDATE`, then the type's advisory lock, then the type's `effective` and
    `announced` rows in ascending version order (the activation job's order). Checks in the
    contract's order: `LEGAL_DOCUMENT_NOT_FOUND`, `LEGAL_DOCUMENT_NOT_DRAFT`,
    `LEGAL_DOCUMENT_TEXTS_MISSING` (kk and ru), `LEGAL_DOCUMENT_NOTICE_TOO_SHORT` (effective_at >=
    now + 10 calendar days), `LEGAL_DOCUMENT_ALREADY_ANNOUNCED`, then
    `LEGAL_DOCUMENT_VERSION_NOT_INCREASING` when the draft is not above the effective version (a
    stale draft must never replace a newer version through the activation job). Writes: the state with
    `announced_at = now`, `announced_by` from the principal, `effective_at` and
    `requires_reconsent`; then `legal_documents.document.published` v1 to the outbox; audit last;
    commit. The activation job makes the version effective when `effective_at` is reached.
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
        self,
        principal: StaffPrincipal,
        version_id: UUID,
        *,
        effective_at: datetime,
        requires_reconsent: bool,
    ) -> AdminVersionDetailRecord:
        try:
            version = await self._repository.lock_version(version_id)
            if version is None:
                raise LegalDocumentNotFoundError()
            if version.status != "draft":
                raise LegalDocumentNotDraftError()
            await self._repository.lock_document_type(version.document_type)
            live = await self._repository.lock_live_versions(version.document_type)
            now = self._clock()
            if not has_authoritative_texts(version.languages):
                raise LegalDocumentTextsMissingError()
            if not notice_is_long_enough(effective_at, now):
                raise LegalDocumentNoticeTooShortError()
            if any(status == "announced" for status, _ in live):
                raise LegalDocumentAlreadyAnnouncedError()
            if not is_increasing(version.version, [number for _, number in live]):
                raise LegalDocumentVersionNotIncreasingError()
            await self._repository.announce(
                version_id,
                announced_at=now,
                announced_by=principal.user_id,
                effective_at=effective_at,
                requires_reconsent=requires_reconsent,
            )
            await self._outbox.emit(
                document_published_event(
                    version_id,
                    document_type=version.document_type,
                    version=version.version,
                    requires_reconsent=requires_reconsent,
                    announced_at=now,
                    effective_at=effective_at,
                )
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="legal_documents.version.announced",
                module="legal_documents",
                object_type="legal_document_version",
                object_id=version_id,
                details={
                    "document_type": version.document_type,
                    "version": version.version,
                    "status": "announced",
                    "effective_at": effective_at.isoformat(),
                    "requires_reconsent": requires_reconsent,
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return await load_admin_version(self._repository, version_id)
