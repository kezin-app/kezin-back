from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, literal, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.blocks.domain.entities import Block, BlockDirection
from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel


def _side(direction: BlockDirection) -> Any:
    """The column that holds the user on the requested side of the block."""
    return BlockModel.blocker_id if direction is BlockDirection.BY else BlockModel.blocked_id


def _to_entity(model: BlockModel) -> Block:
    return Block(
        id=model.id,
        blocker_id=model.blocker_id,
        blocked_id=model.blocked_id,
        created_at=model.created_at,
    )


class SqlAlchemyBlockRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_if_absent(
        self, blocker_id: UUID, blocked_id: UUID, *, created_at: datetime
    ) -> Block | None:
        statement = (
            insert(BlockModel)
            .values(id=uuid4(), blocker_id=blocker_id, blocked_id=blocked_id, created_at=created_at)
            .on_conflict_do_nothing(constraint="uq_block_pair")
            .returning(BlockModel)
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return _to_entity(model) if model is not None else None

    async def get(self, blocker_id: UUID, blocked_id: UUID) -> Block | None:
        model = (
            await self._session.execute(
                select(BlockModel).where(
                    BlockModel.blocker_id == blocker_id, BlockModel.blocked_id == blocked_id
                )
            )
        ).scalar_one_or_none()
        return _to_entity(model) if model is not None else None

    async def delete(self, blocker_id: UUID, blocked_id: UUID) -> Block | None:
        model = (
            await self._session.execute(
                delete(BlockModel)
                .where(BlockModel.blocker_id == blocker_id, BlockModel.blocked_id == blocked_id)
                .returning(BlockModel)
            )
        ).scalar_one_or_none()
        return _to_entity(model) if model is not None else None

    async def list_by_blocker(
        self, blocker_id: UUID, *, newest_first: bool, offset: int, limit: int
    ) -> list[Block]:
        order = (
            (BlockModel.created_at.desc(), BlockModel.id.desc())
            if newest_first
            else (BlockModel.created_at, BlockModel.id)
        )
        rows = await self._session.execute(
            select(BlockModel)
            .where(BlockModel.blocker_id == blocker_id)
            .order_by(*order)
            .offset(offset)
            .limit(limit)
        )
        return [_to_entity(model) for model in rows.scalars()]

    async def count_by_blocker(self, blocker_id: UUID) -> int:
        return int(
            (
                await self._session.execute(
                    select(func.count())
                    .select_from(BlockModel)
                    .where(BlockModel.blocker_id == blocker_id)
                )
            ).scalar_one()
        )

    async def list_blocks(
        self,
        user_id: UUID,
        *,
        direction: BlockDirection,
        newest_first: bool,
        offset: int,
        limit: int,
    ) -> list[Block]:
        order = (
            (BlockModel.created_at.desc(), BlockModel.id.desc())
            if newest_first
            else (BlockModel.created_at, BlockModel.id)
        )
        rows = await self._session.execute(
            select(BlockModel)
            .where(_side(direction) == user_id)
            .order_by(*order)
            .offset(offset)
            .limit(limit)
        )
        return [_to_entity(model) for model in rows.scalars()]

    async def count_blocks(self, user_id: UUID, *, direction: BlockDirection) -> int:
        return int(
            (
                await self._session.execute(
                    select(func.count()).select_from(BlockModel).where(_side(direction) == user_id)
                )
            ).scalar_one()
        )

    async def delete_all_of_user(self, user_id: UUID) -> list[Block]:
        rows = await self._session.execute(
            delete(BlockModel)
            .where(or_(BlockModel.blocker_id == user_id, BlockModel.blocked_id == user_id))
            .returning(BlockModel)
        )
        return sorted(
            (_to_entity(model) for model in rows.scalars()),
            key=lambda block: (block.created_at, block.id),
        )

    async def move_user_blocks(self, from_user_id: UUID, to_user_id: UUID) -> int:
        as_blocker = (
            select(
                func.gen_random_uuid(),
                literal(to_user_id, BlockModel.blocker_id.type),
                BlockModel.blocked_id,
                BlockModel.created_at,
            )
            .where(BlockModel.blocker_id == from_user_id, BlockModel.blocked_id != to_user_id)
            .order_by(BlockModel.created_at)
        )
        as_blocked = (
            select(
                func.gen_random_uuid(),
                BlockModel.blocker_id,
                literal(to_user_id, BlockModel.blocked_id.type),
                BlockModel.created_at,
            )
            .where(BlockModel.blocked_id == from_user_id, BlockModel.blocker_id != to_user_id)
            .order_by(BlockModel.created_at)
        )
        moved = 0
        for source in (as_blocker, as_blocked):
            result = await self._session.execute(
                insert(BlockModel)
                .from_select(["id", "blocker_id", "blocked_id", "created_at"], source)
                .on_conflict_do_nothing(constraint="uq_block_pair")
            )
            moved += max(result.rowcount, 0)  # type: ignore[attr-defined]
        await self._session.execute(
            delete(BlockModel).where(
                or_(BlockModel.blocker_id == from_user_id, BlockModel.blocked_id == from_user_id)
            )
        )
        return moved
