"""INTERIM (epic 10): stands in for events `ModerationTargetReader` (types `event`, `photo`)
until epic 14.

No event exists yet, so no target is found.
"""

from uuid import UUID

from app.common.contracts.moderation_targets import ModerationTargetSnapshot


class EmptyEventTargetReader:
    """INTERIM (epic 10): stands in for events `ModerationTargetReader` until epic 14."""

    supported_types: frozenset[str] = frozenset({"event", "photo"})

    async def snapshot(
        self, target_type: str, target_id: UUID, viewer_id: UUID | None
    ) -> ModerationTargetSnapshot | None:
        return None
