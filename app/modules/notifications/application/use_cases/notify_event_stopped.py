from collections.abc import Sequence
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
from app.modules.notifications.domain.rules.event_reactions import snapshot_audience
from app.modules.notifications.domain.rules.params import EVENT_TITLE


class NotifyEventStoppedUseCase:
    """N5 to the joined and waitlisted users of the payload snapshot when an event is cancelled,
    unpublished or hidden (BRQ-04 S3.2, S5.5; BRQ-13 A6; Decision D-20). The audience is the
    snapshot taken in the events transaction, never a later `EventMembershipReader` read, so a
    waitlisted user gets the item even when participations already closed the waitlist (AD-4).
    Runs on the caller's session; never commits."""

    def __init__(self, ports: CreationPorts, events: EventReader) -> None:
        self._ports = ports
        self._events = events

    async def execute(
        self,
        *,
        source_outbox_id: UUID,
        event_id: UUID,
        variant: NotificationVariant,
        joined_user_ids: Sequence[UUID],
        waitlisted_user_ids: Sequence[UUID],
    ) -> list[UUID]:
        audience = snapshot_audience(joined_user_ids, waitlisted_user_ids)
        if not audience:
            return []
        facts = await read_event_facts(self._events, event_id)
        if facts is None:
            return []
        return await create_notification(
            NotificationDraft(
                recipient_ids=audience,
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
