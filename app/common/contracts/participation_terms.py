"""Participation terms port. Owner: participations. Consumer: events.

Events calls it in its publish, resume, edit, unpublish, hide and cancel transactions; the
audience snapshot goes into the `events.event.*` payloads (BRQ-04 A9, R8, S3.2; BRQ-05 R6, AC8;
AD-16). Bound to the participations implementation (`public/participation_terms_service.py`).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


class CapacityBelowParticipantsError(Exception): ...  # EVENT_CAPACITY_BELOW_PARTICIPANTS (409)


@dataclass(frozen=True)
class EventAudienceSnapshot:
    joined_user_ids: tuple[UUID, ...]  # going, Organizer excluded
    waitlisted_user_ids: tuple[UUID, ...]  # waiting entries, priority entries included
    pending_user_ids: tuple[UUID, ...]  # pending join requests


class ParticipationTermsService(Protocol):
    """Writing port: the caller's session, never commits. Lock order: `events` row (caller,
    FOR UPDATE), then `participation_event_counters` row (FOR UPDATE)."""

    async def apply_event_terms(
        self,
        session: AsyncSession,
        event_id: UUID,
        organizer_id: UUID,
        capacity: int,
        start_at: datetime,
        end_at: datetime,
        material_change_at: datetime | None,
    ) -> EventAudienceSnapshot: ...

    # UPSERT of participation_event_counters: creates the row on first publish; on a resume or an
    # edit updates capacity, start_at, end_at, last_material_change_at; NEVER touches going_count;
    # raises if capacity - 1 < going_count; writes the job requests process_event_start
    # (queueing_lock event_id:start_at) and, on a capacity increase, promote_waitlist. The ONLY
    # update path of the copied start_at / end_at and of the start-job schedule.

    async def set_joinable(
        self,
        session: AsyncSession,
        event_id: UUID,
        joinable: bool,
        reason: Literal["published", "unpublished", "hidden", "cancelled"],
    ) -> EventAudienceSnapshot: ...

    # freezes (False) or resumes (True) joins, requests, waitlist entries and promotions; rows are
    # kept
