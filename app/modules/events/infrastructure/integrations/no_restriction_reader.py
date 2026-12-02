"""INTERIM (epic 14): stands in for reports `ModerationRestrictionReader` until the reports epic.

No moderation action exists yet, so no organizer is restricted.
"""

from uuid import UUID

from app.common.contracts.moderation_restrictions import ActiveRestriction


class NoRestrictionReader:
    """INTERIM (epic 14): stands in for reports `ModerationRestrictionReader` until the reports
    epic."""

    async def get_active_restriction(self, user_id: UUID, kind: str) -> ActiveRestriction | None:
        return None
