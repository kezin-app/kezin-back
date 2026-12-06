from uuid import UUID

from app.common.contracts.event_facts import EventReader
from app.modules.notifications.application.dto import CreationPorts, NotificationDraft
from app.modules.notifications.application.operations.create_notification_operation import (
    create_notification,
)
from app.modules.notifications.application.operations.read_event_facts_operation import (
    read_event_facts,
)
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import (
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
)
from app.modules.notifications.domain.rules.params import EVENT_TITLE


class NotifySeatLostUseCase:
    """N5 with the service variant `seat_released` (a participation ended by release) or
    `no_seat_at_start` (the waitlist closed at the event start) to one user (BRQ-05 S4, AC11,
    A7; Decision Q-PARTICIPATIONS-10). Runs on the caller's session; never commits."""

    def __init__(self, ports: CreationPorts, events: EventReader) -> None:
        self._ports = ports
        self._events = events

    async def execute(
        self,
        *,
        source_outbox_id: UUID,
        event_id: UUID,
        user_id: UUID,
        variant: NotificationVariant,
    ) -> list[UUID]:
        facts = await read_event_facts(self._events, event_id)
        if facts is None:
            return []
        return await create_notification(
            NotificationDraft(
                recipient_ids=[user_id],
                type=NotificationType.EVENT_CANCELLED,
                variant=variant,
                params={EVENT_TITLE: facts.title},
                is_private_event=facts.type == "private",
                target=NotificationTarget(type=NotificationTargetType.EVENT, event_id=event_id),
                source_outbox_id=source_outbox_id,
                event_id=event_id,
                event_title=facts.title,
            ),
            **self._ports.kwargs(),
        )
