from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.common.clock import Clock, utc_now
from app.common.events.jobs import JobDefinition
from app.common.events.outbox import EventOutbox
from app.core.database import UnitOfWork
from app.modules.legal_documents.application.use_cases.activate_due_versions import (
    ActivateDueVersionsUseCase,
)
from app.modules.legal_documents.domain.interfaces.repositories import (
    LegalDocumentActivationRepository,
)

ACTIVATE_DUE_VERSIONS_JOB_NAME: Final = "legal_documents.activate_due_versions"
ACTIVATE_DUE_VERSIONS_CRON: Final = "*/5 * * * *"


def activate_due_versions_job(
    *,
    repository_for: Callable[[AsyncSession], LegalDocumentActivationRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    unit_of_work_for: Callable[[AsyncSession], UnitOfWork],
    clock: Clock = utc_now,
) -> JobDefinition:
    """Every 5 minutes. The job's own session only lists the due types; each type is activated in
    a session of its own on the same engine. A tick's `timestamp` is the run's clock."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        engine = session.bind
        if not isinstance(engine, AsyncEngine):
            raise RuntimeError(
                f"{ACTIVATE_DUE_VERSIONS_JOB_NAME} needs a session bound to an engine "
                "to open one session per type"
            )
        tick = args.get("timestamp")
        run_clock: Clock = clock if tick is None else _fixed(int(tick))
        await ActivateDueVersionsUseCase(
            repository_for(session),
            async_sessionmaker(engine, expire_on_commit=False),
            repository_for=repository_for,
            outbox_for=outbox_for,
            unit_of_work_for=unit_of_work_for,
            clock=run_clock,
        ).execute()

    return JobDefinition(
        name=ACTIVATE_DUE_VERSIONS_JOB_NAME, handler=run, cron=ACTIVATE_DUE_VERSIONS_CRON
    )


def _fixed(tick: int) -> Clock:
    at = datetime.fromtimestamp(tick, tz=UTC)
    return lambda: at
