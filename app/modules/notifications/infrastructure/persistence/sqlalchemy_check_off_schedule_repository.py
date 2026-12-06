from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.domain.entities import DueCheckOff
from app.modules.notifications.domain.enums import CheckOffStatus
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationCheckOffScheduleModel,
)

_OPEN = (CheckOffStatus.SCHEDULED.value, CheckOffStatus.SKIPPED.value)


class SqlAlchemyCheckOffScheduleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def arm(
        self, event_id: UUID, *, organizer_id: UUID, fire_at: datetime, now: datetime
    ) -> None:
        statement = insert(NotificationCheckOffScheduleModel).values(
            event_id=event_id,
            organizer_id=organizer_id,
            fire_at=fire_at,
            status=CheckOffStatus.SCHEDULED.value,
            updated_at=now,
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[NotificationCheckOffScheduleModel.event_id],
                set_={
                    "organizer_id": organizer_id,
                    "fire_at": fire_at,
                    "status": CheckOffStatus.SCHEDULED.value,
                    "updated_at": now,
                },
                where=NotificationCheckOffScheduleModel.status.in_(_OPEN),
            )
        )

    async def cancel(self, event_id: UUID, *, now: datetime) -> None:
        await self._session.execute(
            update(NotificationCheckOffScheduleModel)
            .where(
                NotificationCheckOffScheduleModel.event_id == event_id,
                NotificationCheckOffScheduleModel.status.in_(_OPEN),
            )
            .values(status=CheckOffStatus.CANCELLED.value, updated_at=now)
        )

    async def lock_due(self, now: datetime, limit: int) -> list[DueCheckOff]:
        model = NotificationCheckOffScheduleModel
        rows = await self._session.scalars(
            select(model)
            .where(model.status == CheckOffStatus.SCHEDULED.value, model.fire_at <= now)
            .order_by(model.fire_at, model.event_id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return [
            DueCheckOff(event_id=row.event_id, organizer_id=row.organizer_id, fire_at=row.fire_at)
            for row in rows
        ]

    async def rearm(self, event_id: UUID, *, fire_at: datetime, now: datetime) -> None:
        await self._update_scheduled(event_id, fire_at=fire_at, updated_at=now)

    async def mark_sent(self, event_id: UUID, *, notification_id: UUID, now: datetime) -> None:
        await self._update_scheduled(
            event_id,
            status=CheckOffStatus.SENT.value,
            notification_id=notification_id,
            updated_at=now,
        )

    async def mark_skipped(self, event_id: UUID, *, now: datetime) -> None:
        await self._update_scheduled(event_id, status=CheckOffStatus.SKIPPED.value, updated_at=now)

    async def _update_scheduled(self, event_id: UUID, **values: object) -> None:
        model = NotificationCheckOffScheduleModel
        await self._session.execute(
            update(model)
            .where(model.event_id == event_id, model.status == CheckOffStatus.SCHEDULED.value)
            .values(**values)
        )
