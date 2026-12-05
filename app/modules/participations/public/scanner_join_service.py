from collections.abc import Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.blocks import BlockReader
from app.common.contracts.eligibility import ParticipantEligibilityReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_join_rights import EventJoinRightReader
from app.common.contracts.scanner_join import ScannerJoinCheck
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.use_cases.scanner_join import ScannerJoinUseCase
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository


class ParticipationsScannerJoinService:
    """`ScannerJoinService` (`_ports.md`): `check` reads over the session the service was built
    on; `join_and_confirm` writes on the caller's session and never commits. Lock order:
    `attendance_event_states` row (caller), then the counter row, then the participation insert.
    """

    def __init__(
        self,
        session: AsyncSession,
        participations_for: Callable[[AsyncSession], ParticipationRepository],
        events_for: Callable[[AsyncSession], EventReader],
        eligibility_for: Callable[[AsyncSession], ParticipantEligibilityReader],
        blocks_for: Callable[[AsyncSession], BlockReader],
        join_rights_for: Callable[[AsyncSession], EventJoinRightReader],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._session = session
        self._participations_for = participations_for
        self._events_for = events_for
        self._eligibility_for = eligibility_for
        self._blocks_for = blocks_for
        self._join_rights_for = join_rights_for
        self._outbox_for = outbox_for

    async def check(self, event_id: UUID, user_id: UUID) -> ScannerJoinCheck:
        return await self._use_case(self._session).check(event_id, user_id)

    async def join_and_confirm(self, session: AsyncSession, event_id: UUID, user_id: UUID) -> UUID:
        return await self._use_case(session).join_and_confirm(event_id, user_id)

    def _use_case(self, session: AsyncSession) -> ScannerJoinUseCase:
        return ScannerJoinUseCase(
            self._participations_for(session),
            self._events_for(session),
            self._eligibility_for(session),
            self._blocks_for(session),
            self._join_rights_for(session),
            self._outbox_for(session),
        )
