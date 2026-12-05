from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.contracts.catalogs import CatalogReader
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import get_admin_audit_context, get_catalog_reader
from app.modules.analytics.application.use_cases.export_metrics import ExportMetricsUseCase
from app.modules.analytics.application.use_cases.list_event_metrics import (
    ListEventMetricsUseCase,
)
from app.modules.analytics.application.use_cases.list_weekly_metrics import (
    ListWeeklyMetricsUseCase,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_event_metric_repository import (
    SqlAlchemyEventMetricRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_metrics_state_repository import (
    SqlAlchemyMetricsStateRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_weekly_metric_repository import (
    SqlAlchemyWeeklyMetricRepository,
)


def get_list_weekly_metrics_use_case(
    session: AsyncSession = Depends(get_db),
) -> ListWeeklyMetricsUseCase:
    return ListWeeklyMetricsUseCase(
        SqlAlchemyWeeklyMetricRepository(session), SqlAlchemyMetricsStateRepository(session)
    )


def get_list_event_metrics_use_case(
    session: AsyncSession = Depends(get_db),
    catalogs: CatalogReader = Depends(get_catalog_reader),
) -> ListEventMetricsUseCase:
    return ListEventMetricsUseCase(
        SqlAlchemyEventMetricRepository(session),
        SqlAlchemyMetricsStateRepository(session),
        catalogs,
    )


def get_export_metrics_use_case(
    session: AsyncSession = Depends(get_db),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ExportMetricsUseCase:
    return ExportMetricsUseCase(
        SqlAlchemyWeeklyMetricRepository(session),
        SqlAlchemyEventMetricRepository(session),
        catalogs,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


ListWeeklyMetricsUseCaseDep = Annotated[
    ListWeeklyMetricsUseCase, Depends(get_list_weekly_metrics_use_case)
]
ListEventMetricsUseCaseDep = Annotated[
    ListEventMetricsUseCase, Depends(get_list_event_metrics_use_case)
]
ExportMetricsUseCaseDep = Annotated[ExportMetricsUseCase, Depends(get_export_metrics_use_case)]
