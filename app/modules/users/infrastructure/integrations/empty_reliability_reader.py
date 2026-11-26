"""INTERIM (epic 3): stands in for participations `ReliabilityReader` until the participations
epic.

No confirmation is counted yet: reliability has no percent and no restriction exists.
"""

from uuid import UUID

from app.common.contracts.reliability import OwnReliability, RestrictionInfo

_NO_RELIABILITY = OwnReliability(
    reliability_percent=None, counted_confirmations=0, attended=0, restriction=None
)


class EmptyReliabilityReader:
    """INTERIM (epic 3): stands in for participations `ReliabilityReader` until the
    participations epic."""

    async def get_own_reliability(self, user_id: UUID) -> OwnReliability:
        return _NO_RELIABILITY

    async def get_restriction(self, restriction_id: UUID) -> RestrictionInfo | None:
        return None
