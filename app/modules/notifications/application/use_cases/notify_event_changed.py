from collections.abc import Mapping, Sequence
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
from app.modules.notifications.domain.enums import NotificationTargetType, NotificationType
from app.modules.notifications.domain.rules.event_reactions import (
    change_values,
    is_private_event,
    snapshot_audience,
)
from app.modules.notifications.domain.rules.params import EVENT_TITLE, NEW, OLD


class NotifyEventChangedUseCase:
    """N4 to the joined and waitlisted users of the payload snapshot when the schedule or the
    place of an event changed (BRQ-04 R8, S3.2; BRQ-10 A3, AC1). A second change within 10
    minutes merges into the first item (`create_notification`). Location texts are left out for
    a private event. Runs on the caller's session; never commits."""

    def __init__(self, ports: CreationPorts, events: EventReader) -> None:
        self._ports = ports
        self._events = events

    async def execute(
        self,
        *,
        source_outbox_id: UUID,
        event_id: UUID,
        event_type: object,
        schedule_or_place_changed: bool,
        changed_fields: Sequence[str],
        old: Mapping[str, object],
        new: Mapping[str, object],
        joined_user_ids: Sequence[UUID],
        waitlisted_user_ids: Sequence[UUID],
    ) -> list[UUID]:
        audience = snapshot_audience(joined_user_ids, waitlisted_user_ids)
        if not schedule_or_place_changed or not audience:
            return []
        facts = await read_event_facts(self._events, event_id)
        if facts is None:
            return []
        old_values, new_values = change_values(changed_fields, old, new)
        return await create_notification(
            NotificationDraft(
                recipient_ids=audience,
                type=NotificationType.EVENT_CHANGED,
                variant=None,
                params={EVENT_TITLE: facts.title, OLD: old_values, NEW: new_values},
                is_private_event=is_private_event(event_type),
                target=NotificationTarget(type=NotificationTargetType.EVENT, event_id=event_id),
                source_outbox_id=source_outbox_id,
                event_id=event_id,
                event_title=facts.title,
            ),
            **self._ports.kwargs(),
        )
