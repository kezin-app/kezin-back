import logging
from collections.abc import Sequence
from uuid import UUID

from app.common.contracts.event_facts import EventReader
from app.modules.notifications.application.dto import NotificationCreation, NotificationDraft
from app.modules.notifications.application.operations.create_notification_operation import (
    create_notification,
)
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import NotificationTargetType, NotificationType
from app.modules.notifications.domain.rules.params import EVENT_TITLE, PREVIEW

logger = logging.getLogger(__name__)


class NotifyChatMessageUseCase:
    """`chats.message.sent` -> N9 to the members who were offline when it was sent (BRQ-10 R1,
    R4, R6, A4, A7, AC2, AC17; BRQ-09 S1). The audience is the payload snapshot, never a later
    read of the chat. No author is named; the preview is cut to 60 characters by the params
    builder; N9 stays out of the badge and is held at night."""

    def __init__(self, creation: NotificationCreation, events: EventReader) -> None:
        self._creation = creation
        self._events = events

    async def execute(
        self,
        *,
        source_outbox_id: UUID,
        chat_id: UUID,
        event_id: UUID,
        author_id: UUID,
        preview: str,
        offline_recipient_ids: Sequence[UUID],
    ) -> list[UUID]:
        recipients = [user_id for user_id in offline_recipient_ids if user_id != author_id]
        if not recipients:
            return []
        facts = await self._events.get_event(event_id)
        if facts is None:
            logger.warning("chat_event_missing", extra={"event_id": str(event_id)})
            return []
        creation = self._creation
        return await create_notification(
            NotificationDraft(
                recipient_ids=recipients,
                type=NotificationType.CHAT_MESSAGE,
                variant=None,
                params={EVENT_TITLE: facts.title, PREVIEW: preview},
                is_private_event=facts.type == "private",
                target=NotificationTarget(
                    type=NotificationTargetType.CHAT, event_id=event_id, chat_id=chat_id
                ),
                source_outbox_id=source_outbox_id,
                event_id=event_id,
                event_title=facts.title,
                author_id=author_id,
            ),
            notifications=creation.notifications,
            settings=creation.settings,
            accounts=creation.accounts,
            blocks=creation.blocks,
            outbox=creation.outbox,
            clock=creation.clock,
        )
