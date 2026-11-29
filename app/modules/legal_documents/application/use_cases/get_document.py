from uuid import UUID

from app.modules.legal_documents.application.dto import DocumentDto, OperatorDto
from app.modules.legal_documents.domain.exceptions import LegalDocumentNotFoundError
from app.modules.legal_documents.domain.interfaces.repositories import (
    LegalDocumentQueryRepository,
)


class GetDocumentUseCase:
    """`legal_documents_get_document` (BRQ-14 S2.1-S2.3, R4, R5, R6, A4, AC5, AC6).

    Design notes: read-only, no lock, no commit. A draft or unknown id is
    `LEGAL_DOCUMENT_NOT_FOUND`. The operator comes from the settings handed in at construction.
    """

    def __init__(self, repository: LegalDocumentQueryRepository, operator: OperatorDto) -> None:
        self._repository = repository
        self._operator = operator

    async def execute(self, document_id: UUID) -> DocumentDto:
        document = await self._repository.get_document(document_id)
        if document is None:
            raise LegalDocumentNotFoundError()
        return DocumentDto(document=document, operator=self._operator)
