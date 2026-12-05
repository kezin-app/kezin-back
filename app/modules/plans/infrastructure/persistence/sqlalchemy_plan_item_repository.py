from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.plans.domain.entities import PlanItem
from app.modules.plans.domain.enums import PlanItemRelation, PlanItemRole
from app.modules.plans.infrastructure.persistence.sqlalchemy_models import PlanItemModel


def item_from_model(model: PlanItemModel) -> PlanItem:
    return PlanItem(
        id=model.id,
        user_id=model.user_id,
        event_id=model.event_id,
        role=PlanItemRole(model.role),
        relation=PlanItemRelation(model.relation),
        participation_id=model.participation_id,
        start_at=model.start_at,
        end_at=model.end_at,
        cancelled_at=model.cancelled_at,
        source_aggregate_seq=model.source_aggregate_seq,
        updated_at=model.updated_at,
    )


_EVENT_ITEMS_LOCK_PREFIX = "plans.event_items:"


class SqlAlchemyPlanItemRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(
        self, user_id: UUID, event_id: UUID, role: PlanItemRole, *, for_update: bool = False
    ) -> PlanItem | None:
        statement = select(PlanItemModel).where(
            PlanItemModel.user_id == user_id,
            PlanItemModel.event_id == event_id,
            PlanItemModel.role == role.value,
        )
        if for_update:
            statement = statement.with_for_update()
        model = (
            await self._session.execute(statement.execution_options(populate_existing=True))
        ).scalar_one_or_none()
        return None if model is None else item_from_model(model)

    async def upsert(self, item: PlanItem) -> None:
        values = {
            "relation": item.relation.value,
            "participation_id": item.participation_id,
            "start_at": item.start_at,
            "end_at": item.end_at,
            "cancelled_at": item.cancelled_at,
            "source_aggregate_seq": item.source_aggregate_seq,
            "updated_at": item.updated_at,
        }
        await self._session.execute(
            insert(PlanItemModel)
            .values(
                id=item.id,
                user_id=item.user_id,
                event_id=item.event_id,
                role=item.role.value,
                **values,
            )
            .on_conflict_do_update(index_elements=["user_id", "event_id", "role"], set_=values)
        )

    async def delete(self, user_id: UUID, event_id: UUID, role: PlanItemRole) -> bool:
        result = await self._session.execute(
            delete(PlanItemModel)
            .where(
                PlanItemModel.user_id == user_id,
                PlanItemModel.event_id == event_id,
                PlanItemModel.role == role.value,
            )
            .returning(PlanItemModel.id)
        )
        return result.scalar_one_or_none() is not None

    async def list_by_event(self, event_id: UUID) -> Sequence[PlanItem]:
        models = (
            await self._session.execute(
                select(PlanItemModel)
                .where(PlanItemModel.event_id == event_id)
                .order_by(PlanItemModel.user_id, PlanItemModel.role)
                .execution_options(populate_existing=True)
            )
        ).scalars()
        return [item_from_model(model) for model in models]

    # Story 18-3: organizer-side projection and erasure cleanup.

    async def lock_event_items(self, event_id: UUID) -> None:
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"{_EVENT_ITEMS_LOCK_PREFIX}{event_id}"},
        )

    async def refresh_times_by_event(
        self, event_id: UUID, start_at: datetime, end_at: datetime, updated_at: datetime
    ) -> int:
        result = await self._session.execute(
            update(PlanItemModel)
            .where(
                PlanItemModel.event_id == event_id,
                or_(PlanItemModel.start_at != start_at, PlanItemModel.end_at != end_at),
            )
            .values(start_at=start_at, end_at=end_at, updated_at=updated_at)
            .returning(PlanItemModel.id)
            .execution_options(synchronize_session=False)
        )
        return len(result.scalars().all())

    async def mark_cancelled_by_event(
        self, event_id: UUID, cancelled_at: datetime, updated_at: datetime
    ) -> int:
        result = await self._session.execute(
            update(PlanItemModel)
            .where(PlanItemModel.event_id == event_id, PlanItemModel.cancelled_at.is_(None))
            .values(cancelled_at=cancelled_at, updated_at=updated_at)
            .returning(PlanItemModel.id)
            .execution_options(synchronize_session=False)
        )
        return len(result.scalars().all())

    async def delete_by_user(self, user_id: UUID) -> int:
        result = await self._session.execute(
            delete(PlanItemModel)
            .where(PlanItemModel.user_id == user_id)
            .returning(PlanItemModel.id)
            .execution_options(synchronize_session=False)
        )
        return len(result.scalars().all())
