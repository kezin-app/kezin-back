import logging

from app.common.clock import Clock
from app.common.contracts.attendance_records import AttendanceRecordReader
from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.notifications.domain.enums import DeliveryStatus, NotificationType
from app.modules.notifications.domain.interfaces.repositories import NotificationRepository
from app.modules.notifications.domain.rules.delivery import (
    DISPATCH_JOB_NAME,
    dispatch_queueing_lock,
)

logger = logging.getLogger(__name__)

RELEASE_BATCH_LIMIT = 500


class ReleaseQuietHoursUseCase:
    """`notifications.release_quiet_hours` (`notifications.md` §2 "Quiet hours", §7; BRQ-10 A7):
    held items whose `held_until` has passed become `pending` and get a dispatch request. A held
    N15 is re-checked first: when a participant was marked meanwhile it is dropped and its
    center item deleted. A held item the user already read (an N9 whose chat they opened, story
    20-9) is released without a push: it ends `not_delivered` and stays in the center, read
    (D-NTF-5F-1)."""

    def __init__(
        self,
        notifications: NotificationRepository,
        attendance: AttendanceRecordReader,
        outbox: EventOutbox,
        clock: Clock,
    ) -> None:
        self._notifications = notifications
        self._attendance = attendance
        self._outbox = outbox
        self._clock = clock

    async def execute(self) -> int:
        """The number of held items released, dropped or settled unpushed in this run."""
        now = self._clock()
        due = await self._notifications.lock_due_held(now, RELEASE_BATCH_LIMIT)
        dropped = 0
        for record in due:
            if (
                record.type is NotificationType.CHECK_OFF_REMINDER
                and record.event_id is not None
                and await self._attendance.has_participant_record(record.event_id)
            ):
                await self._notifications.delete(record.id)
                dropped += 1
                continue
            await self._notifications.release(record.id, now=now)
            if record.read_at is not None:
                await self._notifications.set_outcome(
                    record.id, DeliveryStatus.NOT_DELIVERED, None, now=now
                )
                continue
            await self._outbox.request_job(
                JobRequest(
                    job_name=DISPATCH_JOB_NAME,
                    args={"notification_id": str(record.id)},
                    queueing_lock=dispatch_queueing_lock(record.id, now),
                )
            )
        if due:
            logger.info(
                "notifications_quiet_hours_released released=%d dropped=%d",
                len(due) - dropped,
                dropped,
            )
        return len(due)
