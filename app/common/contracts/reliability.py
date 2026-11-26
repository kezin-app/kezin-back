"""Reliability port. Owner: participations. Consumer: users (own ReliabilityCard, staff view).

Until the participations epic, users binds it to an interim adapter with no reliability data.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID


@dataclass(frozen=True)
class RestrictionInfo:
    restriction_id: UUID
    decision_id: UUID  # reports automated_decision or moderation_action id
    user_id: UUID
    source: Literal["automated", "moderator"]
    active: bool  # projection of reports events; exact reads also compare ends_at with now
    reason_code: str
    applied_at: datetime
    ends_at: datetime | None


@dataclass(frozen=True)
class OwnReliability:
    reliability_percent: int | None  # None before 5 counted confirmations
    counted_confirmations: int  # 0-10
    attended: int
    restriction: RestrictionInfo | None


class ReliabilityReader(Protocol):
    async def get_own_reliability(self, user_id: UUID) -> OwnReliability: ...

    async def get_restriction(self, restriction_id: UUID) -> RestrictionInfo | None: ...
