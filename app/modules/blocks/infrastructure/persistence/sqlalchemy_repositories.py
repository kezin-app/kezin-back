from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.blocks.domain.entities import Block
from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel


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
