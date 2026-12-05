"""Event subscribers chats declares (`chats.md` §6.2). The composition root builds them and lists
them in `build_subscribers()`. Delivery is deduplicated by the platform inbox; the chat is keyed
by the payload `event_id` (the meetup id), never by the envelope `outbox_id`."""

from collections.abc import Callable
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts import events_events
from app.common.contracts.event_facts import EventReader
from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.common.events.subscriber import Subscriber
from app.modules.chats.application.dto import PublishedEvent
from app.modules.chats.application.use_cases.cancel_chat import CancelChatUseCase
from app.modules.chats.application.use_cases.create_or_resume_chat import (
    CreateOrResumeChatUseCase,
)
from app.modules.chats.application.use_cases.delete_chat import DeleteChatUseCase
from app.modules.chats.application.use_cases.freeze_chat import FreezeChatUseCase
from app.modules.chats.application.use_cases.update_chat_end import UpdateChatEndUseCase
from app.modules.chats.domain.interfaces.repositories import ChatRepository

CREATE_ON_PUBLISHED_SUBSCRIBER: Final = "chats.create_on_event_published"
UPDATE_END_ON_CHANGED_SUBSCRIBER: Final = "chats.update_end_on_event_changed"
FREEZE_ON_HIDDEN_SUBSCRIBER: Final = "chats.freeze_on_event_hidden"
FREEZE_ON_UNPUBLISHED_SUBSCRIBER: Final = "chats.freeze_on_event_unpublished"
CANCEL_ON_CANCELLED_SUBSCRIBER: Final = "chats.cancel_on_event_cancelled"
DELETE_ON_DATA_PURGED_SUBSCRIBER: Final = "chats.delete_on_event_data_purged"

ChatsFor = Callable[[AsyncSession], ChatRepository]
EventsFor = Callable[[AsyncSession], EventReader]
OutboxFor = Callable[[AsyncSession], EventOutbox]


def _uuid(value: object) -> UUID:
    return UUID(str(value))


def _time(value: object) -> datetime:
    return datetime.fromisoformat(str(value))


class _CreateOnPublishedSubscriber(Subscriber):
    name = CREATE_ON_PUBLISHED_SUBSCRIBER
    event_name = events_events.EVENT_PUBLISHED
    event_version = events_events.EVENT_PUBLISHED_VERSION

    def __init__(self, chats_for: ChatsFor, events_for: EventsFor, outbox_for: OutboxFor) -> None:
        self._chats_for = chats_for
        self._events_for = events_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        await CreateOrResumeChatUseCase(
            self._chats_for(session), self._events_for(session), self._outbox_for(session)
        ).execute(
            PublishedEvent(
                event_id=_uuid(p["event_id"]),
                organizer_id=_uuid(p["organizer_id"]),
                end_at=_time(p["end_at"]),
                published_at=_time(p["published_at"]),
                is_resume=bool(p.get("is_resume", False)),
            )
        )


class _UpdateEndOnChangedSubscriber(Subscriber):
    """Only an edit that changed `end_at` moves the read-only time."""

    name = UPDATE_END_ON_CHANGED_SUBSCRIBER
    event_name = events_events.EVENT_CHANGED
    event_version = events_events.EVENT_CHANGED_VERSION

    def __init__(self, chats_for: ChatsFor) -> None:
        self._chats_for = chats_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        new = p.get("new")
        if "end_at" not in p.get("changed_fields", []) or not isinstance(new, dict):
            return
        if new.get("end_at") is None:
            return
        await UpdateChatEndUseCase(self._chats_for(session)).execute(
            _uuid(p["event_id"]), _time(new["end_at"])
        )


class _FreezeOnHiddenSubscriber(Subscriber):
    name = FREEZE_ON_HIDDEN_SUBSCRIBER
    event_name = events_events.EVENT_HIDDEN
    event_version = events_events.EVENT_HIDDEN_VERSION

    def __init__(self, chats_for: ChatsFor, events_for: EventsFor) -> None:
        self._chats_for = chats_for
        self._events_for = events_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        await FreezeChatUseCase(self._chats_for(session), self._events_for(session)).execute(
            _uuid(p["event_id"]), _time(p["hidden_at"])
        )


class _FreezeOnUnpublishedSubscriber(Subscriber):
    """Only an unpublish from `published` freezes; an event in review has no chat (AD-16 T5b)."""

    name = FREEZE_ON_UNPUBLISHED_SUBSCRIBER
    event_name = events_events.EVENT_UNPUBLISHED
    event_version = events_events.EVENT_UNPUBLISHED_VERSION

    def __init__(self, chats_for: ChatsFor, events_for: EventsFor) -> None:
        self._chats_for = chats_for
        self._events_for = events_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        if p.get("previous_state") != "published":
            return
        await FreezeChatUseCase(self._chats_for(session), self._events_for(session)).execute(
            _uuid(p["event_id"]), _time(p["unpublished_at"])
        )


class _CancelOnCancelledSubscriber(Subscriber):
    name = CANCEL_ON_CANCELLED_SUBSCRIBER
    event_name = events_events.EVENT_CANCELLED
    event_version = events_events.EVENT_CANCELLED_VERSION

    def __init__(self, chats_for: ChatsFor) -> None:
        self._chats_for = chats_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        await CancelChatUseCase(self._chats_for(session)).execute(
            _uuid(p["event_id"]), _time(p["cancelled_at"])
        )


class _DeleteOnDataPurgedSubscriber(Subscriber):
    name = DELETE_ON_DATA_PURGED_SUBSCRIBER
    event_name = events_events.EVENT_DATA_PURGED
    event_version = events_events.EVENT_DATA_PURGED_VERSION

    def __init__(self, chats_for: ChatsFor) -> None:
        self._chats_for = chats_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        await DeleteChatUseCase(self._chats_for(session)).execute(
            _uuid(p["event_id"]), _time(p["purged_at"])
        )


def chat_lifecycle_subscribers(
    chats_for: ChatsFor, events_for: EventsFor, outbox_for: OutboxFor
) -> tuple[Subscriber, ...]:
    """The six reactions to the event lifecycle (CAP-2; AD-16 T1, T4-T8, T10)."""
    return (
        _CreateOnPublishedSubscriber(chats_for, events_for, outbox_for),
        _UpdateEndOnChangedSubscriber(chats_for),
        _FreezeOnHiddenSubscriber(chats_for, events_for),
        _FreezeOnUnpublishedSubscriber(chats_for, events_for),
        _CancelOnCancelledSubscriber(chats_for),
        _DeleteOnDataPurgedSubscriber(chats_for),
    )
