from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query
from fastapi import status as http_status

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams
from app.core.authentication import require_staff_roles
from app.modules.legal_documents.api.dependencies import (
    AnnounceVersionUseCaseDep,
    CreateVersionUseCaseDep,
    GetAdminVersionUseCaseDep,
    ListAdminVersionsUseCaseDep,
    PublishVersionUseCaseDep,
    UpdateDraftTextsUseCaseDep,
)
from app.modules.legal_documents.api.schemas import (
    AdminLegalDocumentAnnounceRequest,
    AdminLegalDocumentStatus,
    AdminLegalDocumentTextUpdateRequest,
    AdminLegalDocumentVersionCreateRequest,
    AdminLegalDocumentVersionPageResponse,
    AdminLegalDocumentVersionResponse,
    Language,
    LegalDocumentType,
)

router = APIRouter(prefix="/admin/legal-documents", tags=["admin_legal_documents"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
VersionIdPath = Annotated[UUID, Path()]
LegalDocumentReaderDep = Annotated[
    StaffPrincipal,
    Depends(
        require_staff_roles(
            StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR, StaffRole.SUPPORT
        )
    ),
]
LegalDocumentWriterDep = Annotated[
    StaffPrincipal, Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN))
]
VersionListParams = Annotated[PaginationParams, Depends(admin_paging("created_at"))]


@router.get(
    "/versions",
    operation_id="admin_legal_documents_list_versions",
    response_model=AdminLegalDocumentVersionPageResponse,
    summary="All versions of all legal documents, drafts included.",
)
async def admin_legal_documents_list_versions(
    _staff: LegalDocumentReaderDep,
    request: VersionListParams,
    use_case: ListAdminVersionsUseCaseDep,
    document_type: Annotated[LegalDocumentType | None, Query()] = None,
    status: Annotated[AdminLegalDocumentStatus | None, Query()] = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminLegalDocumentVersionPageResponse:
    """Sort keys: `created_at` (default), `effective_at`.
    Roles: super_admin, admin, moderator, support (read-only)."""
    page = await use_case.execute(
        request,
        document_type=None if document_type is None else document_type.value,
        status=None if status is None else status.value,
    )
    return AdminLegalDocumentVersionPageResponse.from_page(page)


@router.post(
    "/versions",
    operation_id="admin_legal_documents_create_version",
    response_model=AdminLegalDocumentVersionResponse,
    status_code=http_status.HTTP_201_CREATED,
    summary="Create a draft version of a document.",
)
async def admin_legal_documents_create_version(
    body: AdminLegalDocumentVersionCreateRequest,
    staff: LegalDocumentWriterDep,
    use_case: CreateVersionUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminLegalDocumentVersionResponse:
    """`version` (major.minor) must be greater than every existing version of the type.
    Texts are added with `admin_legal_documents_update_text`. Roles: super_admin, admin."""
    record = await use_case.execute(
        staff,
        document_type=body.document_type.value,
        version=body.version,
        requires_reconsent=body.requires_reconsent,
    )
    return AdminLegalDocumentVersionResponse.from_record(record)


@router.get(
    "/versions/{version_id}",
    operation_id="admin_legal_documents_get_version",
    response_model=AdminLegalDocumentVersionResponse,
    summary="One version with its texts in every language.",
)
async def admin_legal_documents_get_version(
    version_id: VersionIdPath,
    _staff: LegalDocumentReaderDep,
    use_case: GetAdminVersionUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminLegalDocumentVersionResponse:
    """Roles: super_admin, admin, moderator, support (read-only)."""
    return AdminLegalDocumentVersionResponse.from_record(await use_case.execute(version_id))


@router.put(
    "/versions/{version_id}/texts/{language}",
    operation_id="admin_legal_documents_update_text",
    response_model=AdminLegalDocumentVersionResponse,
    summary="Write the text of a draft in one language.",
)
async def admin_legal_documents_update_text(
    version_id: VersionIdPath,
    language: Annotated[Language, Path()],
    body: AdminLegalDocumentTextUpdateRequest,
    staff: LegalDocumentWriterDep,
    use_case: UpdateDraftTextsUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminLegalDocumentVersionResponse:
    """Title, short summary of key terms and full body (Markdown). Editable only while the
    version is a draft. KK and RU are authoritative; EN is a courtesy translation.
    Roles: super_admin, admin."""
    record = await use_case.execute(
        staff,
        version_id,
        language=language.value,
        title=body.title,
        summary=body.summary,
        body=body.body,
    )
    return AdminLegalDocumentVersionResponse.from_record(record)


@router.post(
    "/versions/{version_id}/announce",
    operation_id="admin_legal_documents_announce_version",
    response_model=AdminLegalDocumentVersionResponse,
    summary="Announce a draft with its effective date.",
)
async def admin_legal_documents_announce_version(
    version_id: VersionIdPath,
    body: AdminLegalDocumentAnnounceRequest,
    staff: LegalDocumentWriterDep,
    use_case: AnnounceVersionUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminLegalDocumentVersionResponse:
    """Requires KK and RU texts and `effective_at` >= now + 10 calendar days (A3). Sets
    `requires_reconsent`. Emits `legal_documents.document.published`. One announced version per
    type at a time. Roles: super_admin, admin."""
    record = await use_case.execute(
        staff,
        version_id,
        effective_at=body.effective_at,
        requires_reconsent=body.requires_reconsent,
    )
    return AdminLegalDocumentVersionResponse.from_record(record)


@router.post(
    "/versions/{version_id}/publish",
    operation_id="admin_legal_documents_publish_version",
    response_model=AdminLegalDocumentVersionResponse,
    summary="Make the first version of a document type effective at once.",
)
async def admin_legal_documents_publish_version(
    version_id: VersionIdPath,
    staff: LegalDocumentWriterDep,
    use_case: PublishVersionUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminLegalDocumentVersionResponse:
    """Only for a type with no effective version yet (launch); later versions must be announced
    10 days ahead (Decision D-25). Requires KK and RU texts. Emits
    `legal_documents.document.took_effect`. Roles: super_admin, admin."""
    return AdminLegalDocumentVersionResponse.from_record(await use_case.execute(staff, version_id))
