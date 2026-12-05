from collections.abc import Callable
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.participation_terms import EventAudienceSnapshot
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.use_cases.apply_event_terms import (
    ApplyEventTermsUseCase,
)
from app.modules.participations.application.use_cases.set_event_joinable import (
    SetEventJoinableUseCase,
)
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository


class ParticipationsTermsService:
    """`ParticipationTermsService` (`participations.md` §5.2): a writing port on the caller's
    session that never commits. Lock order: the caller's `events` row, then the counter row."""

    def __init__(
        self,
        participations_for: Callable[[AsyncSession], ParticipationRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._participations_for = participations_for
        self._outbox_for = outbox_for

    async def apply_event_terms(
        self,
        session: AsyncSession,
        event_id: UUID,
        organizer_id: UUID,
        capacity: int,
        start_at: datetime,
        end_at: datetime,
        material_change_at: datetime | None,
    ) -> EventAudienceSnapshot:
        return await ApplyEventTermsUseCase(
            self._participations_for(session), self._outbox_for(session)
        ).execute(event_id, organizer_id, capacity, start_at, end_at, material_change_at)

    async def set_joinable(
        self,
        session: AsyncSession,
        event_id: UUID,
        joinable: bool,
        reason: Literal["published", "unpublished", "hidden", "cancelled"],
    ) -> EventAudienceSnapshot:
        return await SetEventJoinableUseCase(
            self._participations_for(session), self._outbox_for(session)
        ).execute(event_id, joinable)
