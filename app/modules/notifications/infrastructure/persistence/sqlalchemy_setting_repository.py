from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.domain.entities import SettingSwitch
from app.modules.notifications.domain.enums import NotificationType
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationSettingModel,
)


class SqlAlchemySettingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_switches(self, user_id: UUID) -> list[SettingSwitch]:
        models = (
            await self._session.execute(
                select(NotificationSettingModel)
                .where(NotificationSettingModel.user_id == user_id)
                .order_by(NotificationSettingModel.type)
            )
        ).scalars()
        return [
            SettingSwitch(
                type=NotificationType(model.type),
                enabled=model.enabled,
                updated_at=model.updated_at,
            )
            for model in models
        ]

    async def save_switches(
        self, user_id: UUID, switches: Mapping[NotificationType, bool], *, updated_at: datetime
    ) -> None:
        if not switches:
            return
        statement = insert(NotificationSettingModel).values(
            [
                {
                    "user_id": user_id,
                    "type": notification_type.value,
                    "enabled": enabled,
                    "updated_at": updated_at,
                }
                for notification_type, enabled in sorted(switches.items())
            ]
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[NotificationSettingModel.user_id, NotificationSettingModel.type],
                set_={"enabled": statement.excluded.enabled, "updated_at": updated_at},
            )
        )
