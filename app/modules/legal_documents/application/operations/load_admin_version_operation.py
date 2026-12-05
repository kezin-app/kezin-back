from uuid import UUID

from app.modules.legal_documents.domain.entities import AdminVersionDetailRecord
from app.modules.legal_documents.domain.exceptions import LegalDocumentNotFoundError
from app.modules.legal_documents.domain.interfaces.repositories import (
    LegalDocumentAdminRepository,
)


async def load_admin_version(
    repository: LegalDocumentAdminRepository, version_id: UUID
) -> AdminVersionDetailRecord:
    """The version with its texts; `LEGAL_DOCUMENT_NOT_FOUND` for an unknown id."""
    record = await repository.get_version(version_id)
    if record is None:
        raise LegalDocumentNotFoundError()
    return record
