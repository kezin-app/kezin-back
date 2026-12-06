from collections.abc import Collection, Sequence
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.domain.entities import DeviceToken, DueDelivery
from app.modules.notifications.domain.enums import (
    AttemptStatus,
    NotificationType,
    PushPermission,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationDeliveryModel,
    NotificationModel,
    NotificationPushTokenModel,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_notification_repository import (
    notification_record,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_push_token_repository import (
    device_language,
)

_Model = NotificationDeliveryModel


class SqlAlchemyDeliveryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(
        self,
        *,
        notification_id: UUID,
        push_token_id: UUID,
        status: AttemptStatus,
        next_attempt_at: datetime | None,
        last_error_code: str | None,
        now: datetime,
    ) -> None:
        self._session.add(
            _Model(
                id=uuid4(),
                notification_id=notification_id,
                push_token_id=push_token_id,
                status=status.value,
                attempt_count=1,
                next_attempt_at=next_attempt_at,
                last_error_code=last_error_code,
                sent_at=now if status is AttemptStatus.SENT else None,
                created_at=now,
            )
        )
        await self._session.flush()

    async def abandon_failed(self, notification_id: UUID) -> None:
        await self._session.execute(
            update(_Model)
            .where(
                _Model.notification_id == notification_id,
                _Model.status == AttemptStatus.FAILED.value,
            )
            .values(status=AttemptStatus.ABANDONED.value, next_attempt_at=None)
        )

    async def lock_due(self, now: datetime, limit: int) -> list[DueDelivery]:
        rows = (
            await self._session.execute(
                select(_Model, NotificationPushTokenModel, NotificationModel)
                .join(
                    NotificationPushTokenModel,
                    NotificationPushTokenModel.id == _Model.push_token_id,
                )
                .join(NotificationModel, NotificationModel.id == _Model.notification_id)
                .where(_Model.status == AttemptStatus.FAILED.value, _Model.next_attempt_at <= now)
                .order_by(_Model.next_attempt_at, _Model.id)
                .limit(limit)
                .with_for_update(of=(_Model, NotificationModel), skip_locked=True)
            )
        ).all()
        return [
            DueDelivery(
                id=delivery.id,
                attempt_count=delivery.attempt_count,
                first_try_at=delivery.created_at,
                device=DeviceToken(
                    id=token.id,
                    token_ciphertext=token.token_ciphertext,
                    language=device_language(token.language),
                    permission=PushPermission(token.permission),
                    session_id=token.session_id,
                ),
                notification=notification_record(notification),
            )
            for delivery, token, notification in rows
        ]

    async def record_attempt(
        self,
        delivery_id: UUID,
        *,
        status: AttemptStatus,
        attempt_count: int,
        next_attempt_at: datetime | None,
        last_error_code: str | None,
        now: datetime,
    ) -> None:
        values: dict[str, object] = {
            "status": status.value,
            "attempt_count": attempt_count,
            "next_attempt_at": next_attempt_at,
            "last_error_code": last_error_code,
        }
        if status is AttemptStatus.SENT:
            values["sent_at"] = now
        await self._session.execute(update(_Model).where(_Model.id == delivery_id).values(**values))

    async def list_statuses(
        self, notification_ids: Sequence[UUID]
    ) -> dict[UUID, list[AttemptStatus]]:
        statuses: dict[UUID, list[AttemptStatus]] = {
            notification_id: [] for notification_id in notification_ids
        }
        if not notification_ids:
            return statuses
        rows = await self._session.execute(
            select(_Model.notification_id, _Model.status)
            .join(NotificationModel, NotificationModel.id == _Model.notification_id)
            .where(
                _Model.notification_id.in_(notification_ids),
                _Model.created_at >= NotificationModel.created_at,
            )
        )
        for notification_id, status in rows:
            statuses[notification_id].append(AttemptStatus(status))
        return statuses

    async def abandon_failed_for_user(
        self, user_id: UUID, types: Collection[NotificationType]
    ) -> int:
        if not types:
            return 0
        notification_ids = select(NotificationModel.id).where(
            NotificationModel.user_id == user_id,
            NotificationModel.type.in_([item.value for item in types]),
        )
        result = await self._session.execute(
            update(_Model)
            .where(
                _Model.notification_id.in_(notification_ids),
                _Model.status == AttemptStatus.FAILED.value,
            )
            .values(status=AttemptStatus.ABANDONED.value, next_attempt_at=None)
            .returning(_Model.id)
        )
        return len(result.all())
