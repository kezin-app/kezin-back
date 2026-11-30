"""INTERIM (epic 10): stands in for invitations `ModerationTargetReader` (type `invitation`)
until epic 16.

No invitation exists yet, so none is found.
"""

from uuid import UUID

from app.common.contracts.moderation_targets import ModerationTargetSnapshot


class EmptyInvitationTargetReader:
    """INTERIM (epic 10): stands in for invitations `ModerationTargetReader` until epic 16."""

    supported_types: frozenset[str] = frozenset({"invitation"})

    async def snapshot(
        self, target_type: str, target_id: UUID, viewer_id: UUID | None
    ) -> ModerationTargetSnapshot | None:
        return None
