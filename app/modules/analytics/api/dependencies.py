from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.clock import utc_now
from app.common.contracts.catalogs import CatalogReader
from app.common.rate_limit.dependency import client_ip
from app.common.rate_limit.exceptions import RateLimitedError
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import get_admin_audit_context, get_catalog_reader
from app.modules.analytics.application.use_cases.export_kz_user_counts import (
    ExportKzUserCountsUseCase,
)
from app.modules.analytics.application.use_cases.export_metrics import ExportMetricsUseCase
from app.modules.analytics.application.use_cases.get_funnel import GetFunnelUseCase
from app.modules.analytics.application.use_cases.get_kz_user_count_summary import (
    GetKzUserCountSummaryUseCase,
)
from app.modules.analytics.application.use_cases.ingest_events import IngestEventsUseCase
from app.modules.analytics.application.use_cases.list_counters import ListCountersUseCase
from app.modules.analytics.application.use_cases.list_event_metrics import (
    ListEventMetricsUseCase,
)
from app.modules.analytics.application.use_cases.list_kz_user_counts import (
    ListKzUserCountsUseCase,
)
from app.modules.analytics.application.use_cases.list_weekly_metrics import (
    ListWeeklyMetricsUseCase,
)
from app.modules.analytics.domain.rules.ingest_batch import INGEST_LIMIT, INGEST_WINDOW
from app.modules.analytics.infrastructure.integrations.memory_batch_rate_gate import (
    MemoryBatchRateGate,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_daily_counter_repository import (
    SqlAlchemyDailyCounterRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_event_metric_repository import (
    SqlAlchemyEventMetricRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_kz_count_repository import (
    SqlAlchemyKzCountRepository,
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


# One gate per process: the contract counts batches in memory and never stores them (D-26).
_INGEST_RATE_GATE = MemoryBatchRateGate(limit=INGEST_LIMIT, window=INGEST_WINDOW)


def get_ingest_rate_gate() -> MemoryBatchRateGate:
    return _INGEST_RATE_GATE


async def ingest_rate_limit(
    request: Request,
    gate: Annotated[MemoryBatchRateGate, Depends(get_ingest_rate_gate)],
) -> None:
    """60 batches per rolling minute per source address, before the body is validated.

    The address (an IPv6 address as its /64) is only the in-memory key; it is not logged.
    `async` and never awaiting, so it runs on the event loop and the gate needs no lock.
    """
    retry_at = gate.admit(client_ip(request), utc_now())
    if retry_at is not None:
        raise RateLimitedError(retry_at=retry_at, counter="analytics_ingest")


def ingest_events_use_case(session: AsyncSession = Depends(get_db)) -> IngestEventsUseCase:
    return IngestEventsUseCase(
        SqlAlchemyDailyCounterRepository(session), SqlAlchemyUnitOfWork(session)
    )


IngestEventsUseCaseDep = Annotated[IngestEventsUseCase, Depends(ingest_events_use_case)]


def get_funnel_use_case(session: AsyncSession = Depends(get_db)) -> GetFunnelUseCase:
    return GetFunnelUseCase(SqlAlchemyDailyCounterRepository(session))


def list_counters_use_case(session: AsyncSession = Depends(get_db)) -> ListCountersUseCase:
    return ListCountersUseCase(SqlAlchemyDailyCounterRepository(session))


GetFunnelUseCaseDep = Annotated[GetFunnelUseCase, Depends(get_funnel_use_case)]
ListCountersUseCaseDep = Annotated[ListCountersUseCase, Depends(list_counters_use_case)]
