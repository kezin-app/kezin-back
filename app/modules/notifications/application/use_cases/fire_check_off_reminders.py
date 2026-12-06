import logging
from uuid import UUID

from app.common.clock import Clock
from app.common.contracts.attendance_records import AttendanceRecordReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.modules.notifications.application.dto import CreationPorts, NotificationDraft
from app.modules.notifications.application.operations.create_notification_operation import (
    create_notification,
)
from app.modules.notifications.domain.entities import DueCheckOff, NotificationTarget
from app.modules.notifications.domain.enums import NotificationTargetType, NotificationType
from app.modules.notifications.domain.interfaces.repositories import CheckOffScheduleRepository
from app.modules.notifications.domain.rules.check_off import (
    FIRE_BATCH_LIMIT,
    FireVerdict,
    check_off_source_id,
    judge_schedule,
)
from app.modules.notifications.domain.rules.params import EVENT_TITLE

logger = logging.getLogger(__name__)


class FireCheckOffRemindersUseCase:
    """`notifications.fire_check_off_reminders` (story 20-11; BRQ-10 S4, R9, A7, A11, AC13;
    `_lifecycle.md` "Fire-time checks"): every `scheduled` N15 whose `fire_at` has passed is
    re-read at the event. The reminder is created only when the event is published and still ends
    at `fire_at`, someone joined, no participant is marked yet (the author's own record does not
    count) and the organizer has N15 on; otherwise the schedule is `skipped`, or moved when the
    end moved later. The quiet-hours hold of 23:00-08:00 belongs to the creation pipeline and the
    08:00 re-check to `ReleaseQuietHoursUseCase`.

    Runs in the job's transaction (the worker commits). A reader outage raises, so the run
    rolls back and repeats with every schedule still `scheduled`."""

    def __init__(
        self,
        schedules: CheckOffScheduleRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        attendance: AttendanceRecordReader,
        ports: CreationPorts,
        clock: Clock,
    ) -> None:
        self._schedules = schedules
        self._events = events
        self._memberships = memberships
        self._attendance = attendance
        self._ports = ports
        self._clock = clock

    async def execute(self) -> int:
        """The number of reminders created in this run."""
        now = self._clock()
        due = await self._schedules.lock_due(now, FIRE_BATCH_LIMIT)
        sent = 0
        for schedule in due:
            if await self._fire(schedule):
                sent += 1
        if due:
            logger.info("notifications_check_off_fired due=%d sent=%d", len(due), sent)
        return sent

    async def _fire(self, schedule: DueCheckOff) -> bool:
        now = self._clock()
        event_id = schedule.event_id
        facts = await self._events.get_event(event_id)
        verdict = judge_schedule(
            facts.state if facts else None,
            fire_at=schedule.fire_at,
            end_at=facts.end_at if facts else None,
        )
        if facts is None or verdict is FireVerdict.SKIP:
            await self._schedules.mark_skipped(event_id, now=now)
            return False
        if verdict is FireVerdict.REARM:
            await self._schedules.rearm(event_id, fire_at=facts.end_at, now=now)
            return False
        if await self._memberships.count_joined(event_id) == 0:
            await self._schedules.mark_skipped(event_id, now=now)
            return False
        if await self._attendance.has_participant_record(event_id):
            await self._schedules.mark_skipped(event_id, now=now)
            return False
        notification_id = await self._create(facts.organizer_id, event_id, facts.title)
        if notification_id is None:
            await self._schedules.mark_skipped(event_id, now=now)
            return False
        await self._schedules.mark_sent(event_id, notification_id=notification_id, now=now)
        return True

    async def _create(self, organizer_id: UUID, event_id: UUID, title: str) -> UUID | None:
        """None when the pipeline drops the organizer: N15 off, inactive or erased account."""
        created = await create_notification(
            NotificationDraft(
                recipient_ids=[organizer_id],
                type=NotificationType.CHECK_OFF_REMINDER,
                variant=None,
                params={EVENT_TITLE: title},
                is_private_event=False,
                target=NotificationTarget(
                    type=NotificationTargetType.ATTENDANCE_CHECK_OFF, event_id=event_id
                ),
                source_outbox_id=check_off_source_id(event_id),
                event_id=event_id,
                event_title=title,
            ),
            **self._ports.kwargs(),
        )
        return created[0] if created else None
