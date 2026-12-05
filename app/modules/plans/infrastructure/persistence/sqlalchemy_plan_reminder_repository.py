from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.plans.domain.entities import PlanReminder
from app.modules.plans.domain.enums import ReminderKind, ReminderStatus
from app.modules.plans.infrastructure.persistence.sqlalchemy_models import PlanReminderModel

_SCHEDULED = ReminderStatus.SCHEDULED.value


def reminder_from_model(model: PlanReminderModel) -> PlanReminder:
    return PlanReminder(
        id=model.id,
        user_id=model.user_id,
        event_id=model.event_id,
        kind=ReminderKind(model.kind),
        fire_at=model.fire_at,
        status=ReminderStatus(model.status),
        job_id=model.job_id,
        rescheduled_at=model.rescheduled_at,
        sent_at=model.sent_at,
        cancelled_at=model.cancelled_at,
        created_at=model.created_at,
    )


class SqlAlchemyPlanReminderRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_by_user_event(
        self, user_id: UUID, event_id: UUID, *, for_update: bool = False
    ) -> Sequence[PlanReminder]:
        statement = (
            select(PlanReminderModel)
            .where(PlanReminderModel.user_id == user_id, PlanReminderModel.event_id == event_id)
            .order_by(PlanReminderModel.created_at, PlanReminderModel.id)
        )
        if for_update:
            statement = statement.with_for_update()
        models = (
            await self._session.execute(statement.execution_options(populate_existing=True))
        ).scalars()
        return [reminder_from_model(model) for model in models]

    async def add(self, reminder: PlanReminder) -> None:
        await self._session.execute(
            insert(PlanReminderModel).values(
                id=reminder.id,
                user_id=reminder.user_id,
                event_id=reminder.event_id,
                kind=reminder.kind.value,
                fire_at=reminder.fire_at,
                status=reminder.status.value,
                job_id=reminder.job_id,
                rescheduled_at=reminder.rescheduled_at,
                sent_at=reminder.sent_at,
                cancelled_at=reminder.cancelled_at,
                created_at=reminder.created_at,
            )
        )

    async def reschedule(
        self, reminder_id: UUID, fire_at: datetime, rescheduled_at: datetime
    ) -> bool:
        result = await self._session.execute(
            update(PlanReminderModel)
            .where(PlanReminderModel.id == reminder_id, PlanReminderModel.status == _SCHEDULED)
            .values(fire_at=fire_at, rescheduled_at=rescheduled_at)
            .returning(PlanReminderModel.id)
            .execution_options(synchronize_session=False)
        )
        return result.scalar_one_or_none() is not None

    async def cancel(self, reminder_ids: Sequence[UUID], cancelled_at: datetime) -> int:
        if not reminder_ids:
            return 0
        result = await self._session.execute(
            update(PlanReminderModel)
            .where(
                PlanReminderModel.id.in_(list(reminder_ids)),
                PlanReminderModel.status == _SCHEDULED,
            )
            .values(status=ReminderStatus.CANCELLED.value, cancelled_at=cancelled_at)
            .returning(PlanReminderModel.id)
            .execution_options(synchronize_session=False)
        )
        return len(result.scalars().all())

    async def cancel_by_event(self, event_id: UUID, cancelled_at: datetime) -> int:
        result = await self._session.execute(
            update(PlanReminderModel)
            .where(PlanReminderModel.event_id == event_id, PlanReminderModel.status == _SCHEDULED)
            .values(status=ReminderStatus.CANCELLED.value, cancelled_at=cancelled_at)
            .returning(PlanReminderModel.id)
            .execution_options(synchronize_session=False)
        )
        return len(result.scalars().all())

    async def delete_by_user(self, user_id: UUID) -> int:
        result = await self._session.execute(
            delete(PlanReminderModel)
            .where(PlanReminderModel.user_id == user_id)
            .returning(PlanReminderModel.id)
            .execution_options(synchronize_session=False)
        )
        return len(result.scalars().all())

    # Story 18-6: the send job and the sweep.

    async def get(self, reminder_id: UUID, *, for_update: bool = False) -> PlanReminder | None:
        statement = select(PlanReminderModel).where(PlanReminderModel.id == reminder_id)
        if for_update:
            statement = statement.with_for_update()
        model = (
            await self._session.execute(statement.execution_options(populate_existing=True))
        ).scalar_one_or_none()
        return None if model is None else reminder_from_model(model)

    async def mark_sent(self, reminder_id: UUID, sent_at: datetime) -> bool:
        result = await self._session.execute(
            update(PlanReminderModel)
            .where(PlanReminderModel.id == reminder_id, PlanReminderModel.status == _SCHEDULED)
            .values(status=ReminderStatus.SENT.value, sent_at=sent_at)
            .returning(PlanReminderModel.id)
            .execution_options(synchronize_session=False)
        )
        return result.scalar_one_or_none() is not None

    async def cancel_overdue(self, fire_before: datetime, cancelled_at: datetime) -> int:
        result = await self._session.execute(
            update(PlanReminderModel)
            .where(PlanReminderModel.status == _SCHEDULED, PlanReminderModel.fire_at < fire_before)
            .values(status=ReminderStatus.CANCELLED.value, cancelled_at=cancelled_at)
            .returning(PlanReminderModel.id)
            .execution_options(synchronize_session=False)
        )
        return len(result.scalars().all())

    async def list_due(self, now: datetime, limit: int) -> Sequence[PlanReminder]:
        models = (
            await self._session.execute(
                select(PlanReminderModel)
                .where(PlanReminderModel.status == _SCHEDULED, PlanReminderModel.fire_at <= now)
                .order_by(PlanReminderModel.fire_at, PlanReminderModel.id)
                .limit(limit)
            )
        ).scalars()
        return [reminder_from_model(model) for model in models]
