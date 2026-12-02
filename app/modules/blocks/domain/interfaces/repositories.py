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


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
