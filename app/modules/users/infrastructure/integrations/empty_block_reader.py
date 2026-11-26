"""INTERIM (epic 3): stands in for blocks `BlockReader` until the blocks epic.

Nobody can block anybody yet.
"""

from collections.abc import Collection
from uuid import UUID


class EmptyBlockReader:
    """INTERIM (epic 3): stands in for blocks `BlockReader` until the blocks epic."""

    async def has_blocked(self, blocker_id: UUID, blocked_id: UUID) -> bool:
        return False

    async def has_blocked_batch(
        self, pairs: Collection[tuple[UUID, UUID]]
    ) -> frozenset[tuple[UUID, UUID]]:
        return frozenset()

    async def get_blocker_ids(self, user_id: UUID) -> frozenset[UUID]:
        return frozenset()

    async def get_blocked_ids(self, user_id: UUID) -> frozenset[UUID]:
        return frozenset()
