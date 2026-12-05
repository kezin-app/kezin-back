from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import get_admin_audit_context
from app.modules.analytics.application.use_cases.export_kz_user_counts import (
    ExportKzUserCountsUseCase,
)
from app.modules.analytics.application.use_cases.get_kz_user_count_summary import (
    GetKzUserCountSummaryUseCase,
)
from app.modules.analytics.application.use_cases.list_kz_user_counts import (
    ListKzUserCountsUseCase,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_kz_count_repository import (
    SqlAlchemyKzCountRepository,
)


def get_kz_user_count_summary_use_case(
    session: AsyncSession = Depends(get_db),
) -> GetKzUserCountSummaryUseCase:
    return GetKzUserCountSummaryUseCase(SqlAlchemyKzCountRepository(session))


def list_kz_user_counts_use_case(
    session: AsyncSession = Depends(get_db),
) -> ListKzUserCountsUseCase:
    return ListKzUserCountsUseCase(SqlAlchemyKzCountRepository(session))


def export_kz_user_counts_use_case(
    session: AsyncSession = Depends(get_db),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ExportKzUserCountsUseCase:
    return ExportKzUserCountsUseCase(
        SqlAlchemyKzCountRepository(session), audit, session, SqlAlchemyUnitOfWork(session)
    )


GetKzUserCountSummaryUseCaseDep = Annotated[
    GetKzUserCountSummaryUseCase, Depends(get_kz_user_count_summary_use_case)
]
ListKzUserCountsUseCaseDep = Annotated[
    ListKzUserCountsUseCase, Depends(list_kz_user_counts_use_case)
]
ExportKzUserCountsUseCaseDep = Annotated[
    ExportKzUserCountsUseCase, Depends(export_kz_user_counts_use_case)
]
