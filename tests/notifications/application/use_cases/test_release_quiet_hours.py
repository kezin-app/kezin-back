import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from typing import cast
from uuid import UUID, uuid4

from app.common.contracts.attendance_records import AttendanceRecordReader
from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.notifications.application.use_cases.release_quiet_hours import (
    ReleaseQuietHoursUseCase,
)
from app.modules.notifications.domain.entities import NotificationRecord, NotificationTarget
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotificationTargetType,
    NotificationType,
)
from app.modules.notifications.domain.interfaces.repositories import NotificationRepository

RELEASE = datetime(2026, 12, 6, 3, 0, tzinfo=UTC)
MARKED_EVENT, UNMARKED_EVENT = uuid4(), uuid4()


def _held(notification_type: NotificationType, event_id: UUID | None = None) -> NotificationRecord:
    return NotificationRecord(
        id=uuid4(),
        user_id=uuid4(),
        type=notification_type,
        variant=None,
        params={},
        event_id=event_id,
        target=NotificationTarget(type=NotificationTargetType.EVENT, event_id=event_id),
        delivery_status=DeliveryStatus.HELD,
        held_until=RELEASE,
    )


class _Notifications:
    def __init__(self, held: list[NotificationRecord]) -> None:
        self._held = held
        self.released: list[UUID] = []
        self.deleted: list[UUID] = []
        self.outcomes: list[tuple[UUID, DeliveryStatus, object]] = []

    async def lock_due_held(self, now: datetime, limit: int) -> list[NotificationRecord]:
        return self._held

    async def release(self, notification_id: UUID, *, now: datetime) -> None:
        self.released.append(notification_id)

    async def delete(self, notification_id: UUID) -> None:
        self.deleted.append(notification_id)

    async def set_outcome(
        self, notification_id: UUID, status: DeliveryStatus, reason: object, *, now: datetime
    ) -> None:
        self.outcomes.append((notification_id, status, reason))


class _Attendance:
    async def has_participant_record(self, event_id: UUID) -> bool:
        return event_id == MARKED_EVENT


class _Outbox:
    def __init__(self) -> None:
        self.jobs: list[JobRequest] = []

    async def request_job(self, request: JobRequest) -> UUID:
        self.jobs.append(request)
        return uuid4()


def test_held_items_are_released_and_dispatched_and_a_marked_n15_is_dropped() -> None:
    chat = _held(NotificationType.CHAT_MESSAGE)
    reminder = _held(NotificationType.CHECK_OFF_REMINDER, UNMARKED_EVENT)
    marked = _held(NotificationType.CHECK_OFF_REMINDER, MARKED_EVENT)
    notifications, outbox = _Notifications([chat, reminder, marked]), _Outbox()

    count = asyncio.run(
        ReleaseQuietHoursUseCase(
            cast(NotificationRepository, notifications),
            cast(AttendanceRecordReader, _Attendance()),
            cast(EventOutbox, outbox),
            lambda: RELEASE,
        ).execute()
    )

    assert count == 3
    assert notifications.released == [chat.id, reminder.id]
    assert notifications.deleted == [marked.id]
    assert [job.args["notification_id"] for job in outbox.jobs] == [str(chat.id), str(reminder.id)]
    assert {job.job_name for job in outbox.jobs} == {"notifications.dispatch"}


def test_a_held_item_read_before_the_release_is_settled_without_a_dispatch() -> None:
    read = replace(_held(NotificationType.CHAT_MESSAGE), read_at=RELEASE)
    unread = _held(NotificationType.CHAT_MESSAGE)
    notifications, outbox = _Notifications([read, unread]), _Outbox()

    asyncio.run(
        ReleaseQuietHoursUseCase(
            cast(NotificationRepository, notifications),
            cast(AttendanceRecordReader, _Attendance()),
            cast(EventOutbox, outbox),
            lambda: RELEASE,
        ).execute()
    )

    assert notifications.released == [read.id, unread.id]
    assert notifications.outcomes == [(read.id, DeliveryStatus.NOT_DELIVERED, None)]
    assert [job.args["notification_id"] for job in outbox.jobs] == [str(unread.id)]
