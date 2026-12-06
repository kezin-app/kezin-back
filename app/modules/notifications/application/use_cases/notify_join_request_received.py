from uuid import UUID

from app.modules.notifications.application.dto import CreationPorts, NotificationDraft
from app.modules.notifications.application.operations.create_notification_operation import (
    create_notification,
)
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import NotificationTargetType, NotificationType
from app.modules.notifications.domain.rules.params import EVENT_TITLE


class NotifyJoinRequestReceivedUseCase:
    """N1 to the organizer: a user asked to join an approval-only event (BRQ-10 R1; BRQ-05 S2).
    The payload carries the title, so no read is needed. The push is held 23:00-08:00 by the
    pipeline. Runs on the caller's session; never commits."""

    def __init__(self, ports: CreationPorts) -> None:
        self._ports = ports

    async def execute(
        self, *, source_outbox_id: UUID, event_id: UUID, event_title: str, organizer_id: UUID
    ) -> list[UUID]:
        return await create_notification(
            NotificationDraft(
                recipient_ids=[organizer_id],
                type=NotificationType.JOIN_REQUEST_RECEIVED,
                variant=None,
                params={EVENT_TITLE: event_title},
                is_private_event=False,
                target=NotificationTarget(
                    type=NotificationTargetType.EVENT_REQUESTS, event_id=event_id
                ),
                source_outbox_id=source_outbox_id,
                event_id=event_id,
                event_title=event_title,
            ),
            **self._ports.kwargs(),
        )
