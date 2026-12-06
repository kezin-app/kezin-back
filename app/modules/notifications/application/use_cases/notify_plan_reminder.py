import logging
from typing import Final
from uuid import UUID

from app.common.contracts.event_facts import EventReader
from app.modules.notifications.application.dto import NotificationCreation, NotificationDraft
from app.modules.notifications.application.operations.create_notification_operation import (
    create_notification,
)
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import NotificationTargetType, NotificationType
from app.modules.notifications.domain.rules.params import (
    EVENT_TITLE,
    MEETING_POINT,
    PLACE_NAME,
    START_AT,
    RawParamValue,
)

logger = logging.getLogger(__name__)

# `plans.reminder.due` v1 kinds (`_events.md`).
REMINDER_TYPES: Final = {
    "r24": NotificationType.REMINDER_24H,
    "r2": NotificationType.REMINDER_2H,
}


class NotifyPlanReminderUseCase:
    """`plans.reminder.due` -> N6 (r24, with the `confirm_attendance` action) or N7 (r2) to the
    reminded participant (BRQ-10 R1, R4, A7, AC3; BRQ-08 R4, R5, A7). Plans owns the timing and
    the fire-time re-check; this only renders and delivers.

    N7 carries the start time and, for a public event only, the place name and meeting point.
    The params builder drops both for a private event, so its address never reaches a row or a
    push (R4; Decision Q-NOTIFICATIONS-11). Neither type is held at night (A7)."""

    def __init__(self, creation: NotificationCreation, events: EventReader) -> None:
        self._creation = creation
        self._events = events

    async def execute(
        self, *, source_outbox_id: UUID, user_id: UUID, event_id: UUID, kind: str
    ) -> list[UUID]:
        notification_type = REMINDER_TYPES.get(kind)
        if notification_type is None:
            logger.error("reminder_kind_unknown", extra={"kind": kind})
            return []
        facts = await self._events.get_event(event_id)
        if facts is None:
            logger.warning("reminder_event_missing", extra={"event_id": str(event_id)})
            return []
        params: dict[str, RawParamValue | None] = {
            EVENT_TITLE: facts.title,
            START_AT: facts.start_at,
        }
        if notification_type is NotificationType.REMINDER_2H:
            params |= {PLACE_NAME: facts.place_name, MEETING_POINT: facts.meeting_point_text}
        creation = self._creation
        return await create_notification(
            NotificationDraft(
                recipient_ids=(user_id,),
                type=notification_type,
                variant=None,
                params=params,
                is_private_event=facts.type == "private",
                target=NotificationTarget(type=NotificationTargetType.EVENT, event_id=event_id),
                source_outbox_id=source_outbox_id,
                event_id=event_id,
                event_title=facts.title,
            ),
            notifications=creation.notifications,
            settings=creation.settings,
            accounts=creation.accounts,
            blocks=creation.blocks,
            outbox=creation.outbox,
            clock=creation.clock,
        )
