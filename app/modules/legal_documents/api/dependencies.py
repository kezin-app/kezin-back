from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.events.outbox import EventOutbox
from app.core.config import get_settings
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import get_admin_audit_context, get_event_outbox
from app.modules.legal_documents.application.dto import OperatorDto
from app.modules.legal_documents.application.use_cases.announce_version import (
    AnnounceVersionUseCase,
)
from app.modules.legal_documents.application.use_cases.create_version import CreateVersionUseCase
from app.modules.legal_documents.application.use_cases.get_admin_version import (
    GetAdminVersionUseCase,
)
from app.modules.legal_documents.application.use_cases.get_document import GetDocumentUseCase
from app.modules.legal_documents.application.use_cases.list_admin_versions import (
    ListAdminVersionsUseCase,
)
from app.modules.legal_documents.application.use_cases.list_current_documents import (
    ListCurrentDocumentsUseCase,
)
from app.modules.legal_documents.application.use_cases.list_versions import ListVersionsUseCase
from app.modules.legal_documents.application.use_cases.publish_version import (
    PublishVersionUseCase,
)
from app.modules.legal_documents.application.use_cases.update_draft_texts import (
    UpdateDraftTextsUseCase,
)
from app.modules.legal_documents.infrastructure.persistence.sqlalchemy_admin_repository import (
    SqlAlchemyLegalDocumentAdminRepository,
)
from app.modules.legal_documents.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyLegalDocumentQueryRepository,
)


def list_current_documents_use_case(
    session: AsyncSession = Depends(get_db),
) -> ListCurrentDocumentsUseCase:
    return ListCurrentDocumentsUseCase(SqlAlchemyLegalDocumentQueryRepository(session))


def list_versions_use_case(session: AsyncSession = Depends(get_db)) -> ListVersionsUseCase:
    return ListVersionsUseCase(SqlAlchemyLegalDocumentQueryRepository(session))


def get_document_use_case(session: AsyncSession = Depends(get_db)) -> GetDocumentUseCase:
    settings = get_settings()
    operator = OperatorDto(
        name=settings.legal_operator_name, contact_email=settings.legal_operator_contact_email
    )
    return GetDocumentUseCase(SqlAlchemyLegalDocumentQueryRepository(session), operator)


ListCurrentDocumentsUseCaseDep = Annotated[
    ListCurrentDocumentsUseCase, Depends(list_current_documents_use_case)
]
GetDocumentUseCaseDep = Annotated[GetDocumentUseCase, Depends(get_document_use_case)]
ListVersionsUseCaseDep = Annotated[ListVersionsUseCase, Depends(list_versions_use_case)]


def list_admin_versions_use_case(
    session: AsyncSession = Depends(get_db),
) -> ListAdminVersionsUseCase:
    return ListAdminVersionsUseCase(SqlAlchemyLegalDocumentAdminRepository(session))


def get_admin_version_use_case(session: AsyncSession = Depends(get_db)) -> GetAdminVersionUseCase:
    return GetAdminVersionUseCase(SqlAlchemyLegalDocumentAdminRepository(session))


def create_version_use_case(
    session: AsyncSession = Depends(get_db),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> CreateVersionUseCase:
    return CreateVersionUseCase(
        SqlAlchemyLegalDocumentAdminRepository(session),
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def update_draft_texts_use_case(
    session: AsyncSession = Depends(get_db),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> UpdateDraftTextsUseCase:
    return UpdateDraftTextsUseCase(
        SqlAlchemyLegalDocumentAdminRepository(session),
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def announce_version_use_case(
    session: AsyncSession = Depends(get_db),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> AnnounceVersionUseCase:
    return AnnounceVersionUseCase(
        SqlAlchemyLegalDocumentAdminRepository(session),
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def publish_version_use_case(
    session: AsyncSession = Depends(get_db),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> PublishVersionUseCase:
    return PublishVersionUseCase(
        SqlAlchemyLegalDocumentAdminRepository(session),
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


ListAdminVersionsUseCaseDep = Annotated[
    ListAdminVersionsUseCase, Depends(list_admin_versions_use_case)
]
GetAdminVersionUseCaseDep = Annotated[GetAdminVersionUseCase, Depends(get_admin_version_use_case)]
CreateVersionUseCaseDep = Annotated[CreateVersionUseCase, Depends(create_version_use_case)]
UpdateDraftTextsUseCaseDep = Annotated[
    UpdateDraftTextsUseCase, Depends(update_draft_texts_use_case)
]
AnnounceVersionUseCaseDep = Annotated[AnnounceVersionUseCase, Depends(announce_version_use_case)]
PublishVersionUseCaseDep = Annotated[PublishVersionUseCase, Depends(publish_version_use_case)]
