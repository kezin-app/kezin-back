from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.contracts.people import PersonReader
from app.core.database import get_db
from app.core.dependencies import get_admin_audit_context, get_person_reader
from app.modules.audits.application.use_cases.get_action_entry import GetActionEntryUseCase
from app.modules.audits.application.use_cases.list_access_entries import ListAccessEntriesUseCase
from app.modules.audits.application.use_cases.list_action_entries import ListActionEntriesUseCase
from app.modules.audits.domain.interfaces.repositories import AuditReadRepository
from app.modules.audits.infrastructure.persistence.sqlalchemy_audit_read_repository import (
    SqlAlchemyAuditReadRepository,
)


def get_audit_read_repository(session: AsyncSession = Depends(get_db)) -> AuditReadRepository:
    return SqlAlchemyAuditReadRepository(session)


def list_action_entries_use_case(
    repository: AuditReadRepository = Depends(get_audit_read_repository),
    people: PersonReader = Depends(get_person_reader),
) -> ListActionEntriesUseCase:
    return ListActionEntriesUseCase(repository, people)


def get_action_entry_use_case(
    repository: AuditReadRepository = Depends(get_audit_read_repository),
    people: PersonReader = Depends(get_person_reader),
) -> GetActionEntryUseCase:
    return GetActionEntryUseCase(repository, people)


def list_access_entries_use_case(
    repository: AuditReadRepository = Depends(get_audit_read_repository),
    people: PersonReader = Depends(get_person_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ListAccessEntriesUseCase:
    return ListAccessEntriesUseCase(repository, people, audit)


ListActionEntriesUseCaseDep = Annotated[
    ListActionEntriesUseCase, Depends(list_action_entries_use_case)
]
GetActionEntryUseCaseDep = Annotated[GetActionEntryUseCase, Depends(get_action_entry_use_case)]
ListAccessEntriesUseCaseDep = Annotated[
    ListAccessEntriesUseCase, Depends(list_access_entries_use_case)
]
