"""blocks `BlockReader` over the `block` table (`_ports.md`; blocks.md §1.1; BRQ-11 R6, AC7).

A block is one-directional: `has_blocked(blocker, blocked)` is true when `blocker` blocked
`blocked`, never the reverse. `get_blocker_ids(user)` returns who blocked `user`,
`get_blocked_ids(user)` whom `user` blocked. A failing database call raises and the platform
answers 503 `DEPENDENCY_UNAVAILABLE`; the reader never answers "not blocked" on a failure.
"""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel


class BlocksBlockReader:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def has_blocked(self, blocker_id: UUID, blocked_id: UUID) -> bool:
        row = await self._session.execute(
            select(BlockModel.id)
            .where(BlockModel.blocker_id == blocker_id, BlockModel.blocked_id == blocked_id)
            .limit(1)
        )
        return row.scalar_one_or_none() is not None

    async def has_blocked_batch(
        self, pairs: Collection[tuple[UUID, UUID]]
    ) -> frozenset[tuple[UUID, UUID]]:
        wanted = set(pairs)
        if not wanted:
            return frozenset()
        rows = await self._session.execute(
            select(BlockModel.blocker_id, BlockModel.blocked_id).where(
                tuple_(BlockModel.blocker_id, BlockModel.blocked_id).in_(wanted)
            )
        )
        return frozenset((row.blocker_id, row.blocked_id) for row in rows)

    async def get_blocker_ids(self, user_id: UUID) -> frozenset[UUID]:
        rows = await self._session.execute(
            select(BlockModel.blocker_id).where(BlockModel.blocked_id == user_id)
        )
        return frozenset(rows.scalars())

    async def get_blocked_ids(self, user_id: UUID) -> frozenset[UUID]:
        rows = await self._session.execute(
            select(BlockModel.blocked_id).where(BlockModel.blocker_id == user_id)
        )
        return frozenset(rows.scalars())
