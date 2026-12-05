from app.common.admin.paging import build_admin_page
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import PaginatedResponse, PaginationParams
from app.modules.legal_documents.domain.entities import AdminVersionRecord
from app.modules.legal_documents.domain.interfaces.repositories import (
    LegalDocumentAdminRepository,
)
from app.modules.legal_documents.domain.rules.lifecycle import ADMIN_SORT_KEYS


class ListAdminVersionsUseCase:
    """`admin_legal_documents_list_versions` (BRQ-14 4.6, 4.7, R6).

    Design notes: read-only, no lock, no commit, no clock read. Drafts are included. Sort keys
    `created_at` (default) and `effective_at`; any other key is `INVALID_SORT_KEY`. Not an
    access-logged read (no personal data).
    """

    def __init__(self, repository: LegalDocumentAdminRepository) -> None:
        self._repository = repository

    async def execute(
        self, params: PaginationParams, *, document_type: str | None, status: str | None
    ) -> PaginatedResponse[AdminVersionRecord]:
        if params.sort_key not in ADMIN_SORT_KEYS:
            raise InvalidSortKeyError(params.sort_key, list(ADMIN_SORT_KEYS))
        items, total = await self._repository.list_versions(
            document_type=document_type, status=status, params=params
        )
        return build_admin_page(items, params, total)
