from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import utc_now
from app.common.rate_limit.dependency import client_ip
from app.common.rate_limit.exceptions import RateLimitedError
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.modules.analytics.application.use_cases.ingest_events import IngestEventsUseCase
from app.modules.analytics.domain.rules.ingest_batch import INGEST_LIMIT, INGEST_WINDOW
from app.modules.analytics.infrastructure.integrations.memory_batch_rate_gate import (
    MemoryBatchRateGate,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_daily_counter_repository import (
    SqlAlchemyDailyCounterRepository,
)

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
