from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.blocks.domain.entities import Block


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


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
