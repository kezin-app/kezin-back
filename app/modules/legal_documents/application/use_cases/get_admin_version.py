from uuid import UUID

from app.modules.legal_documents.application.operations.load_admin_version_operation import (
    load_admin_version,
)
from app.modules.legal_documents.domain.entities import AdminVersionDetailRecord
from app.modules.legal_documents.domain.interfaces.repositories import (
    LegalDocumentAdminRepository,
)


class GetAdminVersionUseCase:
    """`admin_legal_documents_get_version` (BRQ-14 S2, 4.7).

    Design notes: read-only, no lock, no commit. A draft is returned to staff; an unknown id is
    `LEGAL_DOCUMENT_NOT_FOUND`.
    """

    def __init__(self, repository: LegalDocumentAdminRepository) -> None:
        self._repository = repository

    async def execute(self, version_id: UUID) -> AdminVersionDetailRecord:
        return await load_admin_version(self._repository, version_id)
