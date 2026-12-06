from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.domain.entities import (
    CenterItem,
    MergeCandidate,
    NewNotification,
    NotificationRecord,
    NotificationTarget,
)
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotDeliveredReason,
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
)
from app.modules.notifications.domain.rules.catalog import MARKETING_TYPES
from app.modules.notifications.domain.rules.params import NotificationParams
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationCheckOffScheduleModel,
    NotificationModel,
)

_Model = NotificationModel


def notification_record(model: NotificationModel) -> NotificationRecord:
    return NotificationRecord(
        id=model.id,
        user_id=model.user_id,
        type=NotificationType(model.type),
        variant=NotificationVariant(model.variant) if model.variant else None,
        params=_params(model.params),
        event_id=model.event_id,
        target=NotificationTarget(
            type=NotificationTargetType(model.target_type),
            event_id=model.target_event_id,
            chat_id=model.target_chat_id,
            request_id=model.target_request_id,
            decision_id=model.target_decision_id,
        ),
        delivery_status=DeliveryStatus(model.delivery_status),
        held_until=model.held_until,
        read_at=model.read_at,
    )


def _center_item(model: NotificationModel) -> CenterItem:
    record = notification_record(model)
    return CenterItem(
        id=model.id,
        type=record.type,
        variant=record.variant,
        params=record.params,
        event_id=model.event_id,
        event_title=model.event_title,
        target=record.target,
        created_at=model.created_at,
        is_read=model.read_at is not None,
        counts_in_badge=model.counts_in_badge,
    )


def _live(user_id: UUID, now: datetime) -> list[ColumnElement[bool]]:
    return [
        _Model.user_id == user_id,
        _Model.expires_at > now,
        _Model.delivery_status != DeliveryStatus.DROPPED.value,
    ]


def _params(raw: dict[str, object]) -> NotificationParams:
    params: NotificationParams = {}
    for key, value in raw.items():
        if isinstance(value, dict):
            params[key] = {str(field): str(text) for field, text in value.items()}
        else:
            params[key] = str(value)
    return params


def _new_values(notification: NewNotification) -> dict[str, object]:
    target = notification.target
    return {
        "id": notification.id,
        "user_id": notification.user_id,
        "type": notification.type.value,
        "variant": notification.variant.value if notification.variant else None,
        "params": notification.params,
        "event_id": notification.event_id,
        "event_title": notification.event_title,
        "target_type": target.type.value,
        "target_event_id": target.event_id,
        "target_chat_id": target.chat_id,
        "target_request_id": target.request_id,
        "target_decision_id": target.decision_id,
        "source_outbox_id": notification.source_outbox_id,
        "merge_key": notification.merge_key,
        "merge_window_ends_at": notification.merge_window_ends_at,
        "counts_in_badge": notification.counts_in_badge,
        "delivery_status": notification.delivery_status.value,
        "held_until": notification.held_until,
        "created_at": notification.created_at,
        "updated_at": notification.created_at,
        "expires_at": notification.expires_at,
    }


class SqlAlchemyNotificationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert(self, notification: NewNotification) -> bool:
        statement = (
            insert(_Model)
            .values(**_new_values(notification))
            .on_conflict_do_nothing(constraint="ux_notifications_source")
            .returning(_Model.id)
        )
        return (await self._session.execute(statement)).first() is not None

    async def insert_many(self, notifications: Sequence[NewNotification]) -> None:
        if not notifications:
            return
        statement = (
            insert(_Model)
            .values([_new_values(notification) for notification in notifications])
            .on_conflict_do_nothing(constraint="ux_notifications_source")
        )
        await self._session.execute(statement)

    async def list_ids_by_source(
        self, source_outbox_id: UUID, user_ids: Sequence[UUID]
    ) -> list[UUID]:
        if not user_ids:
            return []
        rows = await self._session.execute(
            select(_Model.id)
            .where(_Model.source_outbox_id == source_outbox_id, _Model.user_id.in_(user_ids))
            .order_by(_Model.id)
        )
        return list(rows.scalars())

    async def lock_merge_candidate(
        self, user_id: UUID, merge_key: str, now: datetime
    ) -> MergeCandidate | None:
        row = (
            await self._session.execute(
                select(_Model.id, _Model.params)
                .where(
                    _Model.user_id == user_id,
                    _Model.merge_key == merge_key,
                    _Model.merge_window_ends_at > now,
                )
                .order_by(_Model.merge_window_ends_at.desc())
                .limit(1)
                .with_for_update()
            )
        ).first()
        if row is None:
            return None
        return MergeCandidate(id=row.id, params=_params(row.params))

    async def apply_merge(
        self,
        notification_id: UUID,
        *,
        params: NotificationParams,
        event_title: str | None,
        now: datetime,
        expires_at: datetime,
    ) -> None:
        values: dict[str, object] = {
            "params": params,
            "created_at": now,
            "updated_at": now,
            "expires_at": expires_at,
            "read_at": None,
            "delivery_status": DeliveryStatus.PENDING.value,
            "not_delivered_reason": None,
        }
        if event_title is not None:
            values["event_title"] = event_title
        await self._session.execute(
            update(_Model).where(_Model.id == notification_id).values(**values)
        )

    async def lock(self, notification_id: UUID) -> NotificationRecord | None:
        model = (
            await self._session.execute(
                select(_Model).where(_Model.id == notification_id).with_for_update()
            )
        ).scalar_one_or_none()
        return None if model is None else notification_record(model)

    async def set_outcome(
        self,
        notification_id: UUID,
        status: DeliveryStatus,
        reason: NotDeliveredReason | None,
        *,
        now: datetime,
    ) -> None:
        values: dict[str, object] = {
            "delivery_status": status.value,
            "not_delivered_reason": reason.value if reason else None,
            "updated_at": now,
        }
        if status is DeliveryStatus.DELIVERED:
            values["delivered_at"] = func.coalesce(_Model.delivered_at, now)
        await self._session.execute(
            update(_Model).where(_Model.id == notification_id).values(**values)
        )

    async def lock_due_held(self, now: datetime, limit: int) -> list[NotificationRecord]:
        models = (
            await self._session.execute(
                select(_Model)
                .where(
                    _Model.delivery_status == DeliveryStatus.HELD.value,
                    _Model.held_until <= now,
                )
                .order_by(_Model.held_until, _Model.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        ).scalars()
        return [notification_record(model) for model in models]

    async def release(self, notification_id: UUID, *, now: datetime) -> None:
        await self._session.execute(
            update(_Model)
            .where(_Model.id == notification_id)
            .values(delivery_status=DeliveryStatus.PENDING.value, held_until=None, updated_at=now)
        )

    async def delete(self, notification_id: UUID) -> None:
        await self._session.execute(delete(_Model).where(_Model.id == notification_id))

    async def delete_expired(self, now: datetime) -> int:
        result = await self._session.execute(delete(_Model).where(_Model.expires_at < now))
        return int(result.rowcount)  # type: ignore[attr-defined]

    async def list_center_page(
        self, user_id: UUID, *, now: datetime, newest_first: bool, offset: int, limit: int
    ) -> list[CenterItem]:
        order = (
            (_Model.created_at.desc(), _Model.id.desc())
            if newest_first
            else (_Model.created_at.asc(), _Model.id.asc())
        )
        models = (
            await self._session.execute(
                select(_Model)
                .where(*_live(user_id, now))
                .order_by(*order)
                .offset(offset)
                .limit(limit)
            )
        ).scalars()
        return [_center_item(model) for model in models]

    async def count_center_items(self, user_id: UUID, *, now: datetime) -> int:
        count = await self._session.scalar(
            select(func.count()).select_from(_Model).where(*_live(user_id, now))
        )
        return int(count or 0)

    async def count_unread_in_badge(self, user_id: UUID, *, now: datetime) -> int:
        count = await self._session.scalar(
            select(func.count())
            .select_from(_Model)
            .where(*_live(user_id, now), _Model.read_at.is_(None), _Model.counts_in_badge)
        )
        return int(count or 0)

    async def mark_read(self, user_id: UUID, notification_id: UUID, *, now: datetime) -> bool:
        live = [_Model.id == notification_id, *_live(user_id, now)]
        marked = (
            await self._session.execute(
                update(_Model)
                .where(*live, _Model.read_at.is_(None))
                .values(read_at=now, updated_at=now)
                .returning(_Model.id)
            )
        ).first()
        if marked is not None:
            return True
        return (await self._session.scalar(select(_Model.id).where(*live))) is not None

    async def mark_all_read(self, user_id: UUID, *, now: datetime) -> None:
        await self._session.execute(
            update(_Model)
            .where(*_live(user_id, now), _Model.read_at.is_(None))
            .values(read_at=now, updated_at=now)
        )

    async def mark_chat_read(self, user_id: UUID, chat_id: UUID, *, now: datetime) -> int:
        result = await self._session.execute(
            update(_Model)
            .where(
                *_live(user_id, now),
                _Model.type == NotificationType.CHAT_MESSAGE.value,
                _Model.target_chat_id == chat_id,
                _Model.read_at.is_(None),
            )
            .values(read_at=now, updated_at=now)
        )
        return int(result.rowcount or 0)  # type: ignore[attr-defined]

    # Account reactions (story 20-7).

    async def delete_for_user(self, user_id: UUID) -> int:
        result = await self._session.execute(
            delete(_Model).where(_Model.user_id == user_id).returning(_Model.id)
        )
        return len(result.all())

    async def delete_for_user_by_status(
        self,
        user_id: UUID,
        types: Collection[NotificationType],
        statuses: Collection[DeliveryStatus],
    ) -> int:
        if not types or not statuses:
            return 0
        result = await self._session.execute(
            delete(_Model)
            .where(
                _Model.user_id == user_id,
                _Model.type.in_([item.value for item in types]),
                _Model.delivery_status.in_([item.value for item in statuses]),
            )
            .returning(_Model.id)
        )
        return len(result.all())

    async def delete_check_off_schedules(self, organizer_id: UUID) -> int:
        schedule = NotificationCheckOffScheduleModel
        result = await self._session.execute(
            delete(schedule)
            .where(schedule.organizer_id == organizer_id)
            .returning(schedule.event_id)
        )
        return len(result.all())

    async def count_marketing_since(
        self, user_ids: Collection[UUID], since: datetime
    ) -> Mapping[UUID, int]:
        if not user_ids:
            return {}
        rows = await self._session.execute(
            select(_Model.user_id, func.count())
            .where(
                _Model.user_id.in_(set(user_ids)),
                _Model.type.in_([item.value for item in MARKETING_TYPES]),
                _Model.created_at >= since,
            )
            .group_by(_Model.user_id)
        )
        return {user_id: count for user_id, count in rows.all()}
