from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.blocks.domain.entities import Block, BlockDirection


class BlockRepository(Protocol):
    """The `block` table on one SQLAlchemy session; never commits."""

    async def insert_if_absent(
        self, blocker_id: UUID, blocked_id: UUID, *, created_at: datetime
    ) -> Block | None:
        """Insert the pair and return the new row, or None when the pair already exists. The
        unique `uq_block_pair` is the only lock, so concurrent requests insert once."""
        ...

    async def get(self, blocker_id: UUID, blocked_id: UUID) -> Block | None: ...

    async def delete(self, blocker_id: UUID, blocked_id: UUID) -> Block | None:
        """Delete the pair and return the removed row, or None when no such block exists."""
        ...

    async def list_by_blocker(
        self, blocker_id: UUID, *, newest_first: bool, offset: int, limit: int
    ) -> list[Block]:
        """The blocker's own blocks by `created_at`, ties by id so pages are stable."""
        ...

    async def count_by_blocker(self, blocker_id: UUID) -> int: ...

    async def list_blocks(
        self,
        user_id: UUID,
        *,
        direction: BlockDirection,
        newest_first: bool,
        offset: int,
        limit: int,
    ) -> list[Block]:
        """Blocks made by (`by`) or against (`against`) the user by `created_at`, ties by id so
        pages are stable (CR 23, staff view)."""
        ...

    async def count_blocks(self, user_id: UUID, *, direction: BlockDirection) -> int: ...

    async def delete_all_of_user(self, user_id: UUID) -> list[Block]:
        """Delete every block where the user is the blocker or the blocked and return the rows,
        oldest first."""
        ...

    async def move_user_blocks(self, from_user_id: UUID, to_user_id: UUID) -> int:
        """Re-attribute the blocks of `from_user_id` (as blocker and as blocked) to `to_user_id`,
        keeping `created_at`. A row that would duplicate an existing pair or become a self-block
        is dropped. Returns the number of rows that moved. No row of `from_user_id` remains."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
