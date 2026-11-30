"""INTERIM (epic 10): stands in for chats `ModerationTargetReader` (type `message`) until
epic 19.

No chat exists yet, so no message is found.
"""

from uuid import UUID

from app.common.contracts.moderation_targets import ModerationTargetSnapshot


class EmptyMessageTargetReader:
    """INTERIM (epic 10): stands in for chats `ModerationTargetReader` until epic 19."""

    supported_types: frozenset[str] = frozenset({"message"})

    async def snapshot(
        self, target_type: str, target_id: UUID, viewer_id: UUID | None
    ) -> ModerationTargetSnapshot | None:
        return None
