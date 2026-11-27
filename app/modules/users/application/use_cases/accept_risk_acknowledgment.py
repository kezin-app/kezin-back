from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.legal_documents import LegalDocumentVersionReader
from app.modules.users.application.dto import AcceptAcknowledgmentCommand
from app.modules.users.domain.entities import Acknowledgment, NewAcknowledgment
from app.modules.users.domain.exceptions import (
    AcknowledgmentDocumentsIncompleteError,
    AcknowledgmentRequestInvalidError,
    DocumentVersionNotCurrentError,
)
from app.modules.users.domain.interfaces.repositories import ConsentRepository, UnitOfWork
from app.modules.users.domain.rules.acknowledgments import (
    acknowledgment_document_problem,
    documents_key,
    ordered_acknowledgment_documents,
)
from app.modules.users.domain.rules.registration_documents import DocumentSetProblem


class AcceptRiskAcknowledgmentUseCase:
    """`users_accept_risk_acknowledgment` (users.yaml; BRQ-01 S2.4, S6.1-S6.3, A21, A22, R14,
    AC15).

    The documents are exactly the type's required set: an extra or duplicate document → 422
    `VALIDATION_FAILED`, a missing one → 422 `ACKNOWLEDGMENT_DOCUMENTS_INCOMPLETE`; each must be
    the current version (409 `DOCUMENT_VERSION_NOT_CURRENT`). One row is kept per (user, type,
    document set): accepting the same set again returns the stored row.
    """

    def __init__(
        self,
        consents: ConsentRepository,
        legal_documents: LegalDocumentVersionReader,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._consents = consents
        self._legal_documents = legal_documents
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, command: AcceptAcknowledgmentCommand) -> Acknowledgment:
        problem = acknowledgment_document_problem(command.type, command.documents)
        if problem is DocumentSetProblem.MALFORMED:
            raise AcknowledgmentRequestInvalidError()
        if problem is DocumentSetProblem.MISSING:
            raise AcknowledgmentDocumentsIncompleteError()
        for document in command.documents:
            if not await self._legal_documents.is_current(document.document_type, document.version):
                raise DocumentVersionNotCurrentError()

        documents = ordered_acknowledgment_documents(command.type, command.documents)
        try:
            acknowledgment = await self._consents.insert_or_get_acknowledgment(
                user_id,
                NewAcknowledgment(
                    type=command.type, documents=documents, documents_key=documents_key(documents)
                ),
                self._clock(),
            )
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
        return acknowledgment
