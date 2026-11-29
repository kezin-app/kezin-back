from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.modules.legal_documents.application.dto import OperatorDto
from app.modules.legal_documents.application.use_cases.get_document import GetDocumentUseCase
from app.modules.legal_documents.application.use_cases.list_current_documents import (
    ListCurrentDocumentsUseCase,
)
from app.modules.legal_documents.application.use_cases.list_versions import ListVersionsUseCase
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
