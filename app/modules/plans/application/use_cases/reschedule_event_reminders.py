import logging
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.events.outbox import EventOutbox
from app.modules.plans.application.operations.sync_reminders_operation import sync_reminders
from app.modules.plans.domain.interfaces.repositories import (
    PlanItemRepository,
    PlanReminderRepository,
)

logger = logging.getLogger(__name__)


class RescheduleEventRemindersUseCase:
    """`events.event.changed` and `events.event.published` with `is_resume` → re-request the
    reminders of every going participant from the current `EventReader` start (BRQ-08 A6, AC7;
    `plans.md` §6.2, §7; `_lifecycle.md` T4, T7).

    The clock is read once. Order: the event's plans lock (D-PLN-36); the event from
    `EventReader`, never the payload `old`/`new` copy (an unknown or cancelled event is
    skipped); the going users from `EventMembershipReader.list_joined_user_ids` (D-PLN-44),
    without erased users and the Organizer; then `sync_reminders` per user. A change that did
    not move the start writes nothing (`changed_fields` is not trusted, D-PLN-30). A resume
    (`rerequest`) also requests the unchanged reminders again (D-PLN-45).
    """

    def __init__(
        self,
        items: PlanItemRepository,
        reminders: PlanReminderRepository,
        accounts: AccountReader,
        events: EventReader,
        memberships: EventMembershipReader,
        outbox: EventOutbox,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._items = items
        self._reminders = reminders
        self._accounts = accounts
        self._events = events
        self._memberships = memberships
        self._outbox = outbox
        self._clock = clock

    async def execute(self, event_id: UUID, *, rerequest: bool) -> int:
        now = self._clock()
        await self._items.lock_event_items(event_id)
        facts = await self._events.get_event(event_id)
        if facts is None or facts.state == "cancelled" or facts.cancelled_at is not None:
            logger.info("plans_reminders_reschedule_skipped reason=no_event event_id=%s", event_id)
            return 0
        going = [
            user_id
            for user_id in await self._memberships.list_joined_user_ids(event_id)
            if user_id != facts.organizer_id
        ]
        erased = await self._accounts.filter_erased(going) if going else frozenset()
        users = [user_id for user_id in going if user_id not in erased]
        for user_id in users:
            await sync_reminders(
                self._reminders,
                self._outbox,
                user_id,
                event_id,
                facts.start_at,
                now,
                rerequest=rerequest,
            )
        return len(users)
