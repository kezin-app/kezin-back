"""Audits implementation of the `AuditService` port (`app/common/contracts/audit.py`)."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.audit import AuditAccessInput, AuditActionInput, AuditService
from app.common.events.outbox import EventOutbox
from app.modules.audits.application.use_cases.record_access import RecordAccessUseCase
from app.modules.audits.application.use_cases.record_action import RecordActionUseCase
from app.modules.audits.domain.interfaces.repositories import (
    AuditAccessRepository,
    AuditActionRepository,
)


class AuditsAuditService(AuditService):
    """Writing port (AD-3): works on the caller's `AsyncSession` and never commits.

    `record_action` runs `RecordActionUseCase` and `record_access` runs `RecordAccessUseCase`,
    each built on the caller's session; their docstrings state what is written, locked and
    emitted. Database errors propagate and roll the caller back.
    """

    def __init__(
        self,
        *,
        action_repository_for: Callable[[AsyncSession], AuditActionRepository],
        access_repository_for: Callable[[AsyncSession], AuditAccessRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
        request_id: Callable[[], str | None],
        clock: Clock = utc_now,
    ) -> None:
        self._action_repository_for = action_repository_for
        self._access_repository_for = access_repository_for
        self._outbox_for = outbox_for
        self._request_id = request_id
        self._clock = clock

    async def record_action(self, session: AsyncSession, entry: AuditActionInput) -> UUID:
        use_case = RecordActionUseCase(
            self._action_repository_for(session),
            self._outbox_for(session),
            self._request_id,
            clock=self._clock,
        )
        return await use_case.execute(entry)

    async def record_access(self, session: AsyncSession, entry: AuditAccessInput) -> UUID:
        use_case = RecordAccessUseCase(self._access_repository_for(session), clock=self._clock)
        return await use_case.execute(entry)
