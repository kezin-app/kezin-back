from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, delete, func, not_, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.plans.domain.entities import PlanItem
from app.modules.plans.domain.enums import PlanItemRelation, PlanItemRole, PlanSection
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

    # Story 18-4: the My events list.

    async def list_for_user(
        self,
        user_id: UUID,
        section: PlanSection,
        now: datetime,
        *,
        descending: bool,
        offset: int,
        limit: int,
    ) -> tuple[Sequence[PlanItem], int]:
        condition = and_(PlanItemModel.user_id == user_id, _section_condition(section, now))
        total = (
            await self._session.execute(
                select(func.count()).select_from(PlanItemModel).where(condition)
            )
        ).scalar_one()
        order = (
            (
                PlanItemModel.start_at.desc(),
                PlanItemModel.event_id.desc(),
                PlanItemModel.role.desc(),
            )
            if descending
            else (
                PlanItemModel.start_at.asc(),
                PlanItemModel.event_id.asc(),
                PlanItemModel.role.asc(),
            )
        )
        models = (
            await self._session.execute(
                select(PlanItemModel)
                .where(condition)
                .order_by(*order)
                .offset(offset)
                .limit(limit)
                .execution_options(populate_existing=True)
            )
        ).scalars()
        return [item_from_model(model) for model in models], total

    # Story 18-7: the My events tab badge.

    async def list_all_for_user(self, user_id: UUID) -> Sequence[PlanItem]:
        models = (
            await self._session.execute(
                select(PlanItemModel)
                .where(PlanItemModel.user_id == user_id)
                .execution_options(populate_existing=True)
            )
        ).scalars()
        return [item_from_model(model) for model in models]


def _section_condition(section: PlanSection, now: datetime) -> ColumnElement[bool]:
    """`domain/rules/sections.py` in SQL (Q-PLANS-1; D-PLN-61)."""
    upcoming = and_(
        PlanItemModel.end_at > now,
        not_(and_(PlanItemModel.cancelled_at.is_not(None), PlanItemModel.start_at <= now)),
    )
    if section is PlanSection.UPCOMING:
        return upcoming
    return and_(
        not_(upcoming),
        or_(
            PlanItemModel.role == PlanItemRole.ORGANIZER.value,
            PlanItemModel.relation == PlanItemRelation.GOING.value,
        ),
    )
