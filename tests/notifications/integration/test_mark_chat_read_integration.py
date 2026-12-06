"""`NotificationRepository.mark_chat_read` on the migrated tables (story 20-9; BRQ-10 R6;
Decision D-20: reading a chat marks its unread N9 items read)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.modules.notifications.domain.entities import NewNotification, NotificationTarget
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotificationTargetType,
    NotificationType,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationModel,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_notification_repository import (
    SqlAlchemyNotificationRepository,
)
from tests.integration_helpers import run_db_operation

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)


def _insert(
    user_id: UUID,
    chat_id: UUID,
    *,
    notification_type: NotificationType = NotificationType.CHAT_MESSAGE,
    status: DeliveryStatus = DeliveryStatus.DELIVERED,
    expires_at: datetime = NOW + timedelta(days=30),
) -> UUID:
    event_id = uuid4()
    notification = NewNotification(
        id=uuid4(),
        user_id=user_id,
        type=notification_type,
        variant=None,
        params={"event_title": "Board games"},
        event_id=event_id,
        event_title="Board games",
        target=NotificationTarget(
            type=NotificationTargetType.CHAT, event_id=event_id, chat_id=chat_id
        ),
        source_outbox_id=uuid4(),
        merge_key=None,
        merge_window_ends_at=None,
        counts_in_badge=False,
        delivery_status=status,
        held_until=None,
        created_at=NOW - timedelta(minutes=5),
        expires_at=expires_at,
    )

    async def insert(session: Any) -> None:
        assert await SqlAlchemyNotificationRepository(session).insert(notification)
        await session.commit()

    run_db_operation(insert)
    return notification.id


def _read_ats() -> dict[UUID, datetime | None]:
    async def query(session: Any) -> dict[UUID, datetime | None]:
        rows = await session.execute(select(NotificationModel.id, NotificationModel.read_at))
        return {row[0]: row[1] for row in rows}

    return run_db_operation(query)


def _mark(user_id: UUID, chat_id: UUID) -> int:
    async def mark(session: Any) -> int:
        marked = await SqlAlchemyNotificationRepository(session).mark_chat_read(
            user_id, chat_id, now=NOW
        )
        await session.commit()
        return marked

    return run_db_operation(mark)


def test_only_the_users_unread_n9_of_that_chat_are_marked() -> None:
    user, other_user, chat, other_chat = uuid4(), uuid4(), uuid4(), uuid4()
    mine_1 = _insert(user, chat)
    mine_2 = _insert(user, chat, status=DeliveryStatus.HELD)
    other_chat_item = _insert(user, other_chat)
    other_user_item = _insert(other_user, chat)
    not_n9 = _insert(user, chat, notification_type=NotificationType.EVENT_CHANGED)
    expired = _insert(user, chat, expires_at=NOW - timedelta(minutes=1))
    dropped = _insert(user, chat, status=DeliveryStatus.DROPPED)

    assert _mark(user, chat) == 2

    read = _read_ats()
    assert read[mine_1] == NOW and read[mine_2] == NOW
    assert [
        read[item] for item in (other_chat_item, other_user_item, not_n9, expired, dropped)
    ] == [None] * 5


def test_a_repeated_mark_keeps_the_first_read_time_and_marks_nothing() -> None:
    user, chat = uuid4(), uuid4()
    item = _insert(user, chat)
    assert _mark(user, chat) == 1

    assert _mark(user, chat) == 0

    assert _read_ats()[item] == NOW
