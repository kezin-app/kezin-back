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


class NotifyJoinRequestDecidedUseCase:
    """N2 to the requester: the organizer approved or declined the request (BRQ-10 R1; BRQ-05
    S2). The item opens the request in My requests (BRQ-02 S8). An approval that put the user on
    the waitlist (approved while full) is still an approval; N3 follows when a seat opens. Runs
    on the caller's session; never commits."""

    def __init__(self, ports: CreationPorts, events: EventReader) -> None:
        self._ports = ports
        self._events = events

    async def execute(
        self,
        *,
        source_outbox_id: UUID,
        event_id: UUID,
        request_id: UUID,
        requester_id: UUID,
        approved: bool,
    ) -> list[UUID]:
        facts = await read_event_facts(self._events, event_id)
        if facts is None:
            return []
        return await create_notification(
            NotificationDraft(
                recipient_ids=[requester_id],
                type=NotificationType.JOIN_REQUEST_DECIDED,
                variant=NotificationVariant.APPROVED if approved else NotificationVariant.DECLINED,
                params={EVENT_TITLE: facts.title},
                is_private_event=facts.type == "private",
                target=NotificationTarget(
                    type=NotificationTargetType.REQUEST, request_id=request_id
                ),
                source_outbox_id=source_outbox_id,
                event_id=event_id,
                event_title=facts.title,
            ),
            **self._ports.kwargs(),
        )
