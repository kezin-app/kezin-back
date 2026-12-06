from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import StaffRole
from app.modules.notifications.domain.entities import NewStaffAlert, StaffAlertRecord
from app.modules.notifications.domain.enums import StaffAlertType
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationStaffAlertModel,
)

_Model = NotificationStaffAlertModel


class SqlAlchemyStaffAlertRepository:
    """`notification_staff_alerts` (story 20-12). Never commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert(self, alert: NewStaffAlert) -> bool:
        # No conflict target: the idempotency index is a partial expression index, and any
        # unique conflict on a staff alert means the same alert.
        statement = (
            insert(_Model)
            .values(
                id=alert.id,
                alert_type=alert.alert_type.value,
                roles=list(alert.roles),
                recipient_user_id=alert.recipient_user_id,
                object_type=alert.object_type,
                object_id=alert.object_id,
                params=alert.params,
                created_at=alert.created_at,
            )
            .on_conflict_do_nothing()
            .returning(_Model.id)
        )
        return (await self._session.execute(statement)).first() is not None

    async def lock(self, alert_id: UUID) -> StaffAlertRecord | None:
        model = (
            await self._session.execute(
                select(_Model).where(_Model.id == alert_id).with_for_update()
            )
        ).scalar_one_or_none()
        return None if model is None else _record(model)

    async def get(self, alert_id: UUID) -> StaffAlertRecord | None:
        model = (
            await self._session.execute(select(_Model).where(_Model.id == alert_id))
        ).scalar_one_or_none()
        return None if model is None else _record(model)

    async def mark_email_sent(self, alert_id: UUID, *, now: datetime) -> None:
        await self._session.execute(
            update(_Model).where(_Model.id == alert_id).values(email_sent_at=now)
        )


def _record(model: NotificationStaffAlertModel) -> StaffAlertRecord:
    return StaffAlertRecord(
        id=model.id,
        alert_type=StaffAlertType(model.alert_type),
        roles=cast(tuple[StaffRole, ...], tuple(model.roles)),
        recipient_user_id=model.recipient_user_id,
        params={str(key): str(value) for key, value in model.params.items()},
        email_sent_at=model.email_sent_at,
        object_type=model.object_type,
        object_id=model.object_id,
    )
