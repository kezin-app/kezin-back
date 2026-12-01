"""INTERIM (epic 14): stands in for participations `ParticipationTermsService` until the
participations epic.

No participation exists yet, so there is no counter row to write and no audience to snapshot.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.participation_terms import EventAudienceSnapshot

_EMPTY_AUDIENCE = EventAudienceSnapshot(
    joined_user_ids=(), waitlisted_user_ids=(), pending_user_ids=()
)


class NoParticipationTermsApplier:
    """INTERIM (epic 14): stands in for participations `ParticipationTermsService` until the
    participations epic. Writes nothing and never raises `CapacityBelowParticipantsError`."""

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
        return _EMPTY_AUDIENCE

    async def set_joinable(
        self,
        session: AsyncSession,
        event_id: UUID,
        joinable: bool,
        reason: Literal["published", "unpublished", "hidden", "cancelled"],
    ) -> EventAudienceSnapshot:
        return _EMPTY_AUDIENCE
