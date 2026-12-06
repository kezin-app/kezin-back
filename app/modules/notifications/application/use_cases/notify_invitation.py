import logging
from uuid import UUID

from app.common.contracts.event_facts import EventReader
from app.modules.notifications.application.dto import NotificationCreation, NotificationDraft
from app.modules.notifications.application.operations.create_notification_operation import (
    create_notification,
)
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import NotificationTargetType, NotificationType
from app.modules.notifications.domain.rules.params import EVENT_TITLE

logger = logging.getLogger(__name__)


class NotifyInvitationUseCase:
    """`invitations.invitation.sent` -> N12 to the invitee (BRQ-10 R1, A4, A7; BRQ-07 R9, R10).

    The sender never appears in the row, the text or the push (R4). An invitee who blocked the
    sender gets nothing, and a switched-off N12 creates nothing (the pipeline filters both). N12
    is held at night. A declined invitation or a block emits no event this reacts to."""

    def __init__(self, creation: NotificationCreation, events: EventReader) -> None:
        self._creation = creation
        self._events = events

    async def execute(
        self, *, source_outbox_id: UUID, event_id: UUID, sender_id: UUID, invitee_id: UUID
    ) -> list[UUID]:
        facts = await self._events.get_event(event_id)
        if facts is None:
            logger.warning("invitation_event_missing", extra={"event_id": str(event_id)})
            return []
        creation = self._creation
        return await create_notification(
            NotificationDraft(
                recipient_ids=(invitee_id,),
                type=NotificationType.EVENT_INVITATION,
                variant=None,
                params={EVENT_TITLE: facts.title},
                is_private_event=facts.type == "private",
                target=NotificationTarget(type=NotificationTargetType.EVENT, event_id=event_id),
                source_outbox_id=source_outbox_id,
                event_id=event_id,
                event_title=facts.title,
                author_id=sender_id,
            ),
            notifications=creation.notifications,
            settings=creation.settings,
            accounts=creation.accounts,
            blocks=creation.blocks,
            outbox=creation.outbox,
            clock=creation.clock,
        )
