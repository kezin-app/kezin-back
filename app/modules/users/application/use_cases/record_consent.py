from collections.abc import Sequence
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.legal_documents import LegalDocumentType, LegalDocumentVersionReader
from app.common.events.outbox import EventOutbox
from app.modules.users.application.dto import ConsentsDto, RecordConsentCommand
from app.modules.users.application.mappers.consents_mapper import to_consents_dto
from app.modules.users.application.operations.compute_pending_consents_operation import (
    compute_pending_consents,
)
from app.modules.users.domain.entities import ConsentRecord, DocumentVersion, NewConsentRecord
from app.modules.users.domain.enums import ConsentType
from app.modules.users.domain.events import consent_changed_event
from app.modules.users.domain.exceptions import (
    ConsentRequestInvalidError,
    ConsentRequiredError,
    ConsentWithdrawalRequiresDeletionError,
    DocumentVersionNotCurrentError,
)
from app.modules.users.domain.interfaces.repositories import ConsentRepository, UnitOfWork
from app.modules.users.domain.rules.consent_changes import (
    grant_document_problem,
    is_allowed_change,
    is_c1_withdrawal,
    is_full_c1_set,
    is_reset_notice_due,
    is_unchanged_state,
    merge_reconsent_documents,
)
from app.modules.users.domain.rules.legal_document_versions import pending_c1_document_types
from app.modules.users.domain.rules.registration_documents import (
    C1_DOCUMENT_TYPES,
    DocumentSetProblem,
)


class RecordConsentUseCase:
    """`users_record_consent` (users.yaml; BRQ-02 S4.2, A6, A7, R6, AC7; BRQ-01 A22, R9;
    BRQ-14 S2.3, AC6; BRQ-10 S2, A8).

    Checks, in order: a C1 withdrawal is account deletion (409
    `CONSENT_WITHDRAWAL_REQUIRES_DELETION`); the method must fit the type and direction (422
    `VALIDATION_FAILED`); a grant lists the consent's documents (malformed set → 422
    `VALIDATION_FAILED`, missing document → 422 `CONSENT_REQUIRED`), each in its current version
    (409 `DOCUMENT_VERSION_NOT_CURRENT`). An accepted change appends one record and emits
    `users.consent.changed` in one transaction. A withdrawal stores no documents; a C1
    re-consent stores the full C1 set with the accepted versions (a merge that lacks a C1
    document → 422 `CONSENT_REQUIRED`). A change whose result equals the current state of the
    type writes no record and emits nothing. A response that shows the C5 reset notice marks it
    seen in the same transaction, as the GET does (D-E3-13).
    """

    def __init__(
        self,
        consents: ConsentRepository,
        legal_documents: LegalDocumentVersionReader,
        outbox: EventOutbox,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._consents = consents
        self._legal_documents = legal_documents
        self._outbox = outbox
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, command: RecordConsentCommand) -> ConsentsDto:
        if is_c1_withdrawal(command.consent_type, command.granted):
            raise ConsentWithdrawalRequiresDeletionError()
        if not is_allowed_change(command.consent_type, command.granted, command.method):
            raise ConsentRequestInvalidError(field_name="method")

        latest = await self._consents.get_latest_consent_records(user_id)
        documents = (
            await self._granted_documents(command, latest.get(ConsentType.C1))
            if command.granted
            else ()
        )
        updated = dict(latest)
        try:
            if not is_unchanged_state(latest.get(command.consent_type), command.granted, documents):
                record = await self._consents.insert_consent_record(
                    user_id,
                    NewConsentRecord(
                        consent_type=command.consent_type,
                        granted=command.granted,
                        documents=documents,
                        method=command.method,
                    ),
                    self._clock(),
                )
                await self._outbox.emit(consent_changed_event(record))
                updated[record.consent_type] = record
            c5 = updated.get(ConsentType.C5)
            if c5 is not None and is_reset_notice_due(c5):
                await self._consents.mark_reset_notice_seen(c5.id, self._clock())
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise

        c1 = updated.get(ConsentType.C1)
        pending = await compute_pending_consents(
            self._legal_documents,
            latest_c1_documents=None if c1 is None else c1.documents,
            language=command.language,
        )
        return to_consents_dto(updated, pending)

    async def _granted_documents(
        self, command: RecordConsentCommand, latest_c1: ConsentRecord | None
    ) -> tuple[DocumentVersion, ...]:
        pending_types = await self._pending_c1_types(command, latest_c1)
        problem = grant_document_problem(command.consent_type, command.documents, pending_types)
        if problem is DocumentSetProblem.MALFORMED:
            raise ConsentRequestInvalidError(field_name="documents")
        if problem is DocumentSetProblem.MISSING:
            raise ConsentRequiredError()
        if not await self._all_current(command.documents):
            raise DocumentVersionNotCurrentError()
        if command.consent_type is not ConsentType.C1:
            return tuple(command.documents)
        merged = merge_reconsent_documents(
            None if latest_c1 is None else latest_c1.documents, command.documents
        )
        if not is_full_c1_set(merged):
            raise ConsentRequiredError()
        return merged

    async def _pending_c1_types(
        self, command: RecordConsentCommand, latest_c1: ConsentRecord | None
    ) -> tuple[LegalDocumentType, ...]:
        if command.consent_type is not ConsentType.C1:
            return ()
        baselines = await self._legal_documents.get_reconsent_baselines(C1_DOCUMENT_TYPES)
        return pending_c1_document_types(
            None if latest_c1 is None else latest_c1.documents, baselines
        )

    async def _all_current(self, documents: Sequence[DocumentVersion]) -> bool:
        for document in documents:
            if not await self._legal_documents.is_current(document.document_type, document.version):
                return False
        return True
