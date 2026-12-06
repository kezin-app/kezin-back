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
from app.modules.notifications.domain.rules.params import EVENT_TITLE, RULE_CODE


class NotifyEventStatusUseCase:
    """N8 to the organizer: the event is under review, published or declined, its place changed
    its opening hours, or a photo was removed (BRQ-10 4.2; BRQ-04 S4.2, A17, A20; Decision D-20:
    the last two have no N-type of their own). Runs on the caller's session; never commits.

    `title` is the payload title when the event carries one; without it the title is read
    through `EventReader`. Moderator-written texts (the decline reason, the photo reason) are
    not params, so the item shows only the rule code (BRQ-10 R4, the params whitelist)."""

    def __init__(self, ports: CreationPorts, events: EventReader) -> None:
        self._ports = ports
        self._events = events

    async def execute(
        self,
        *,
        source_outbox_id: UUID,
        event_id: UUID,
        organizer_id: UUID,
        variant: NotificationVariant,
        title: str | None = None,
        rule_code: str | None = None,
    ) -> list[UUID]:
        event_title = title
        if event_title is None:
            facts = await read_event_facts(self._events, event_id)
            if facts is None:
                return []
            event_title = facts.title
        params = {EVENT_TITLE: event_title, RULE_CODE: rule_code}
        return await create_notification(
            NotificationDraft(
                recipient_ids=[organizer_id],
                type=NotificationType.EVENT_REVIEW_STATUS,
                variant=variant,
                params=params,
                is_private_event=False,
                target=NotificationTarget(type=NotificationTargetType.EVENT, event_id=event_id),
                source_outbox_id=source_outbox_id,
                event_id=event_id,
                event_title=event_title,
            ),
            **self._ports.kwargs(),
        )
