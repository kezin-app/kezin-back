from app.common.localization.service import get_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.legal_documents.application.dto import DocumentPageDto
from app.modules.legal_documents.domain.interfaces.repositories import (
    LegalDocumentQueryRepository,
)
from app.modules.legal_documents.domain.rules.documents import VERSION_SORT_KEYS


class ListVersionsUseCase:
    """`legal_documents_list_versions` (BRQ-14 R6, 4.6, A3, S2.2).

    Design notes: read-only, no lock, no commit, no clock read. Drafts are never listed. An
    explicit `language` keeps only the versions that have a text in it; without it the resolved
    `Accept-Language` picks the text and a missing one falls back to ru.
    """

    def __init__(self, repository: LegalDocumentQueryRepository) -> None:
        self._repository = repository

    async def execute(
        self,
        params: BaseListRequest,
        *,
        language: str | None,
        document_type: str | None,
        status: str | None,
    ) -> DocumentPageDto:
        if params.sort_key not in VERSION_SORT_KEYS:
            raise InvalidSortKeyError(params.sort_key, list(VERSION_SORT_KEYS))
        items, total = await self._repository.list_versions(
            document_type=document_type,
            language=language or get_locale(),
            language_filter=language is not None,
            status=status,
            sort_key=params.sort_key,
            sorting_method=SortingMethod(params.sorting_method),
            offset=pagination_offset(params),
            limit=params.limit,
        )
        return DocumentPageDto(
            items=tuple(items),
            pagination=build_pagination_meta(
                page=params.page_number, limit=params.limit, total_items=total
            ),
        )
