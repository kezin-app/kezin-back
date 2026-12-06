"""Chat reactions (story 20-9; `notifications.md` §6.2; BRQ-10 R1, R4, R6, A4, A7, AC2, AC17;
BRQ-09 S1). Each subscriber calls one use case on the delivery's session; the platform inbox
makes a redelivery a no-op. Payload values arrive as JSON text."""

from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.chats_events import (
    MESSAGE_SENT,
    MESSAGE_SENT_VERSION,
    READ_MARKER_MOVED,
    READ_MARKER_MOVED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.application.subscribers._creation import creation_for
from app.modules.notifications.application.use_cases.mark_chat_notifications_read import (
    MarkChatNotificationsReadUseCase,
)
from app.modules.notifications.application.use_cases.notify_chat_message import (
    NotifyChatMessageUseCase,
)

NOTIFY_CHAT_MESSAGE_SUBSCRIBER: Final = "notifications.notify_chat_message"
MARK_CHAT_READ_SUBSCRIBER: Final = "notifications.mark_chat_read"


def build_chats_subscribers(deps: NotificationDeps) -> tuple[Subscriber, ...]:
    return (_MessageSentSubscriber(deps), _ReadMarkerMovedSubscriber(deps))


class _MessageSentSubscriber(Subscriber):
    """`chats.message.sent` -> N9 to the offline recipients of the payload snapshot."""

    name = NOTIFY_CHAT_MESSAGE_SUBSCRIBER
    event_name = MESSAGE_SENT
    event_version = MESSAGE_SENT_VERSION

    def __init__(self, deps: NotificationDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        deps = self._deps
        payload = event.payload
        await NotifyChatMessageUseCase(
            creation_for(deps, session), deps.events_for(session)
        ).execute(
            source_outbox_id=event.outbox_id,
            chat_id=UUID(str(payload["chat_id"])),
            event_id=UUID(str(payload["event_id"])),
            author_id=UUID(str(payload["author_id"])),
            preview=str(payload.get("preview") or ""),
            offline_recipient_ids=[UUID(str(item)) for item in payload["offline_recipient_ids"]],
        )


class _ReadMarkerMovedSubscriber(Subscriber):
    """`chats.read_marker.moved` -> the user's unread N9 items of that chat are marked read."""

    name = MARK_CHAT_READ_SUBSCRIBER
    event_name = READ_MARKER_MOVED
    event_version = READ_MARKER_MOVED_VERSION

    def __init__(self, deps: NotificationDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        deps = self._deps
        await MarkChatNotificationsReadUseCase(deps.notifications_for(session), deps.clock).execute(
            user_id=UUID(str(event.payload["user_id"])),
            chat_id=UUID(str(event.payload["chat_id"])),
        )
