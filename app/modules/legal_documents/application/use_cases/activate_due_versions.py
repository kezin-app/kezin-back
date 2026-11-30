import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.core.database import UnitOfWork
from app.modules.legal_documents.domain.events import document_took_effect_event
from app.modules.legal_documents.domain.interfaces.repositories import (
    LegalDocumentActivationRepository,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ActivationRun:
    activated: int
    failed: int


class ActivateDueVersionsUseCase:
    """`legal_documents.activate_due_versions` (BRQ-14 4.6, A3; BRQ-01 A22; BRQ-10 A8, R3).

    Design notes: the clock is read once, at the start, and every type is judged against that
    instant. The job's own session only lists the due types. Each type is then activated in a
    session and transaction of its own, so one failing type never undoes another. Per type the
    order is: lock the type's `effective` and `announced` rows `FOR UPDATE` in ascending version
    order (one type per transaction, so no two locks are held), supersede the old effective
    version, then make the announced one effective, then emit `took_effect` v1 to the outbox; the
    commit is the unit of work's. A second run finds nothing due.
    """

    def __init__(
        self,
        listing: LegalDocumentActivationRepository,
        new_session: Callable[[], AbstractAsyncContextManager[AsyncSession]],
        *,
        repository_for: Callable[[AsyncSession], LegalDocumentActivationRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
        unit_of_work_for: Callable[[AsyncSession], UnitOfWork],
        clock: Clock = utc_now,
    ) -> None:
        self._listing = listing
        self._new_session = new_session
        self._repository_for = repository_for
        self._outbox_for = outbox_for
        self._unit_of_work_for = unit_of_work_for
        self._clock = clock

    async def execute(self) -> ActivationRun:
        now = self._clock()
        activated = 0
        failed = 0
        for document_type in await self._listing.list_due_types(now):
            try:
                if await self._activate(document_type, now):
                    activated += 1
            except Exception:
                failed += 1
                logger.exception(
                    "legal_documents_activation_failed document_type=%s", document_type
                )
        logger.log(
            logging.WARNING if failed else logging.INFO,
            "legal_documents_activated activated=%s failed=%s",
            activated,
            failed,
        )
        return ActivationRun(activated=activated, failed=failed)

    async def _activate(self, document_type: str, now: datetime) -> bool:
        async with self._new_session() as session:
            unit_of_work = self._unit_of_work_for(session)
            try:
                activated = await self._activate_in(session, document_type, now)
                await unit_of_work.commit()
            except BaseException:
                await unit_of_work.rollback()
                raise
        return activated

    async def _activate_in(self, session: AsyncSession, document_type: str, now: datetime) -> bool:
        repository = self._repository_for(session)
        rows = await repository.lock_type(document_type)
        announced = next((row for row in rows if row.status == "announced"), None)
        if announced is None or announced.effective_at is None or announced.effective_at > now:
            return False
        previous = next((row for row in rows if row.status == "effective"), None)
        if previous is not None:
            await repository.supersede(previous.id, now)
        await repository.make_effective(announced.id)
        await self._outbox_for(session).emit(
            document_took_effect_event(
                announced,
                effective_at=announced.effective_at,
                superseded_version=None if previous is None else previous.version,
            )
        )
        return True
