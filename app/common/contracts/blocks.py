"""Block port. Owner: blocks. Consumers: events, participations, invitations, chats,
notifications, users.

Until the blocks epic, users binds it to an interim adapter in which nobody blocked anybody.
"""

from collections.abc import Collection
from typing import Protocol
from uuid import UUID


class BlockReader(Protocol):
    async def has_blocked(self, blocker_id: UUID, blocked_id: UUID) -> bool: ...

    async def has_blocked_batch(
        self, pairs: Collection[tuple[UUID, UUID]]
    ) -> frozenset[tuple[UUID, UUID]]: ...  # returns the (blocker_id, blocked_id) pairs that exist

    async def get_blocker_ids(self, user_id: UUID) -> frozenset[UUID]: ...  # who blocked user_id

    async def get_blocked_ids(self, user_id: UUID) -> frozenset[UUID]: ...  # whom user_id blocked
