from collections.abc import Collection, Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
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

    async def list_disabled_user_ids(
        self, user_ids: Collection[UUID], notification_type: NotificationType
    ) -> frozenset[UUID]:
        if not user_ids:
            return frozenset()
        rows = await self._session.execute(
            select(NotificationSettingModel.user_id).where(
                NotificationSettingModel.user_id.in_(user_ids),
                NotificationSettingModel.type == notification_type.value,
                NotificationSettingModel.enabled.is_(False),
            )
        )
        return frozenset(rows.scalars())

    async def delete_for_user(self, user_id: UUID) -> int:
        result = await self._session.execute(
            delete(NotificationSettingModel)
            .where(NotificationSettingModel.user_id == user_id)
            .returning(NotificationSettingModel.type)
        )
        return len(result.all())
