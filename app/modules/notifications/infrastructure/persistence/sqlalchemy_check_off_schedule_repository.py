from datetime import datetime
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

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
