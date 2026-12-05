from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_account_reader,
    get_admin_audit_context,
    get_event_outbox,
    get_person_reader,
)
from app.modules.blocks.application.use_cases.create_block import CreateBlockUseCase
from app.modules.blocks.application.use_cases.delete_block import DeleteBlockUseCase
from app.modules.blocks.application.use_cases.list_admin_blocks import ListAdminBlocksUseCase
from app.modules.blocks.application.use_cases.list_blocks import ListBlocksUseCase
from app.modules.blocks.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyBlockRepository,
)


def create_block_use_case(
    session: AsyncSession = Depends(get_db),
    accounts: AccountReader = Depends(get_account_reader),
    people: PersonReader = Depends(get_person_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> CreateBlockUseCase:
    return CreateBlockUseCase(
        SqlAlchemyBlockRepository(session),
        accounts,
        people,
        outbox,
        SqlAlchemyUnitOfWork(session),
    )


CreateBlockUseCaseDep = Annotated[CreateBlockUseCase, Depends(create_block_use_case)]


def list_blocks_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
) -> ListBlocksUseCase:
    return ListBlocksUseCase(SqlAlchemyBlockRepository(session), people)


ListBlocksUseCaseDep = Annotated[ListBlocksUseCase, Depends(list_blocks_use_case)]


def delete_block_use_case(
    session: AsyncSession = Depends(get_db),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> DeleteBlockUseCase:
    return DeleteBlockUseCase(
        SqlAlchemyBlockRepository(session), outbox, SqlAlchemyUnitOfWork(session)
    )


DeleteBlockUseCaseDep = Annotated[DeleteBlockUseCase, Depends(delete_block_use_case)]


def list_admin_blocks_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ListAdminBlocksUseCase:
    return ListAdminBlocksUseCase(SqlAlchemyBlockRepository(session), people, audit)


ListAdminBlocksUseCaseDep = Annotated[ListAdminBlocksUseCase, Depends(list_admin_blocks_use_case)]
