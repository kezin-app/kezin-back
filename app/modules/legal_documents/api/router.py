from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BeforeValidator, StringConstraints

from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.core.security import guest_rate_limit
from app.modules.legal_documents.api.dependencies import (
    GetDocumentUseCaseDep,
    ListCurrentDocumentsUseCaseDep,
    ListVersionsUseCaseDep,
)
from app.modules.legal_documents.api.schemas import (
    Language,
    LegalDocumentPageResponse,
    LegalDocumentResponse,
    LegalDocumentStatus,
    LegalDocumentType,
)

router = APIRouter(prefix="/legal-documents", tags=["legal_documents"])


def _blank_is_missing(value: object) -> object:
    return None if isinstance(value, str) and not value.strip() else value


# Contract headers of the legal document operations. `Accept-Language` is read by the locale
# middleware and `X-Client-Instance` only keys the guest rate limit.
ClientPlatformHeader = Annotated[
    Literal["ios", "android", "web"] | None,
    Header(
        alias="X-Client-Platform",
        description="Client platform, used for the version gate and per-platform config.",
    ),
]
AppVersionHeader = Annotated[
    str | None,
    Header(
        alias="X-App-Version",
        pattern=r"^\d+\.\d+\.\d+$",
        description="Installed app version (semver). Trace BRQ-01 S9, R15.",
    ),
]
ClientInstanceHeader = Annotated[
    Annotated[str, StringConstraints(min_length=16, max_length=64)] | None,
    BeforeValidator(_blank_is_missing),
    Header(
        alias="X-Client-Instance",
        description=(
            "Random value generated per app install, used only as a rate-limit key for guests."
        ),
    ),
]
AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
SortKeyQuery = Annotated[
    str,
    Query(
        min_length=1,
        description=(
            "Column to sort by; each operation lists its allowed values. "
            "Invalid → INVALID_SORT_KEY (422)."
        ),
    ),
]


@router.get(
    "",
    operation_id="legal_documents_list_current",
    response_model=LegalDocumentPageResponse,
    summary="Current legal documents, with announced upcoming versions.",
    dependencies=[Depends(guest_rate_limit())],
)
async def legal_documents_list_current(
    use_case: ListCurrentDocumentsUseCaseDep,
    page_number: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    sorting_method: Annotated[SortingMethod, Query()] = SortingMethod.DESC,
    sort_key: SortKeyQuery = "document_type",
    language: Annotated[Language | None, Query()] = None,
    document_type: Annotated[LegalDocumentType | None, Query()] = None,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    client_instance: ClientInstanceHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> LegalDocumentPageResponse:
    """Guest-callable (`security: []`). Allowed sort_key: document_type, effective_at."""
    params = BaseListRequest(
        page_number=page_number, limit=limit, sorting_method=sorting_method, sort_key=sort_key
    )
    result = await use_case.execute(
        params,
        language=None if language is None else language.value,
        document_type=None if document_type is None else document_type.value,
    )
    return LegalDocumentPageResponse.from_dto(result)


@router.get(
    "/versions",
    operation_id="legal_documents_list_versions",
    response_model=LegalDocumentPageResponse,
    summary="Version history of legal documents.",
    dependencies=[Depends(guest_rate_limit())],
)
async def legal_documents_list_versions(
    use_case: ListVersionsUseCaseDep,
    page_number: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    sorting_method: Annotated[SortingMethod, Query()] = SortingMethod.DESC,
    sort_key: SortKeyQuery = "effective_at",
    document_type: Annotated[LegalDocumentType | None, Query()] = None,
    language: Annotated[Language | None, Query()] = None,
    status: Annotated[LegalDocumentStatus | None, Query()] = None,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    client_instance: ClientInstanceHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> LegalDocumentPageResponse:
    """Guest-callable (`security: []`). Never returns drafts. Allowed sort_key: effective_at,
    version (numeric by major, minor)."""
    params = BaseListRequest(
        page_number=page_number, limit=limit, sorting_method=sorting_method, sort_key=sort_key
    )
    result = await use_case.execute(
        params,
        language=None if language is None else language.value,
        document_type=None if document_type is None else document_type.value,
        status=None if status is None else status.value,
    )
    return LegalDocumentPageResponse.from_dto(result)


@router.get(
    "/{document_id}",
    operation_id="legal_documents_get_document",
    response_model=LegalDocumentResponse,
    summary="One legal document version: summary first, then full text.",
    dependencies=[Depends(guest_rate_limit())],
)
async def legal_documents_get_document(
    document_id: UUID,
    use_case: GetDocumentUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    client_instance: ClientInstanceHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> LegalDocumentResponse:
    """Guest-callable (`security: []`). A draft or unknown id is `LEGAL_DOCUMENT_NOT_FOUND`."""
    return LegalDocumentResponse.from_dto(await use_case.execute(document_id))
