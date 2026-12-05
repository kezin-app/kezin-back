"""The chats subscribers read the `_events.md` payload fields after the outbox JSON conversion and
filter the events that do not concern the chat."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from app.common.events.envelope import EventEnvelope
from app.common.events.json_safe import to_json_safe
from app.common.events.subscriber import Subscriber
from app.modules.chats.application.subscribers import chat_lifecycle_subscribers
from app.modules.chats.domain.enums import ChatState
from tests.chats.fakes import (
    NOW,
    FakeEventReader,
    FakeOutbox,
    InMemoryChatRepository,
    make_chat,
    make_facts,
)


def _subscribers(chats: InMemoryChatRepository, events: FakeEventReader) -> dict[str, Subscriber]:
    built = chat_lifecycle_subscribers(
        lambda _s: chats,
        lambda _s: events,
        lambda _s: FakeOutbox(),
    )
    return {item.event_name: item for item in built}


def _deliver(subscriber: Subscriber, payload: dict[str, Any]) -> None:
    envelope = EventEnvelope(
        outbox_id=uuid4(),
        name=subscriber.event_name,
        version=subscriber.event_version,
        occurred_at=datetime.now(UTC),
        aggregate_type="event",
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=to_json_safe(payload, "payload"),
    )
    asyncio.run(subscriber.handle(envelope, None))  # type: ignore[arg-type]


def test_the_six_subscribers_have_stable_names() -> None:
    names = {s.name for s in _subscribers(InMemoryChatRepository(), FakeEventReader()).values()}

    assert names == {
        "chats.create_on_event_published",
        "chats.update_end_on_event_changed",
        "chats.freeze_on_event_hidden",
        "chats.freeze_on_event_unpublished",
        "chats.cancel_on_event_cancelled",
        "chats.delete_on_event_data_purged",
    }


def test_published_creates_the_chat_from_the_payload() -> None:
    chats = InMemoryChatRepository()
    event_id, organizer_id = uuid4(), uuid4()

    _deliver(
        _subscribers(chats, FakeEventReader())["events.event.published"],
        {
            "event_id": event_id,
            "organizer_id": organizer_id,
            "end_at": NOW + timedelta(days=1),
            "published_at": NOW,
            "is_resume": False,
        },
    )

    assert chats.chats[event_id].organizer_id == organizer_id


def test_changed_moves_the_end_only_when_end_at_changed() -> None:
    chat = make_chat()
    chats = InMemoryChatRepository({chat.event_id: chat})
    changed = _subscribers(chats, FakeEventReader())["events.event.changed"]
    new_end = chat.event_end_at + timedelta(hours=1)

    _deliver(
        changed,
        {"event_id": chat.event_id, "changed_fields": ["title"], "new": {"end_at": new_end}},
    )
    assert chats.chats[chat.event_id].event_end_at == chat.event_end_at

    _deliver(
        changed,
        {"event_id": chat.event_id, "changed_fields": ["end_at"], "new": {"end_at": new_end}},
    )
    assert chats.chats[chat.event_id].event_end_at == new_end


def test_unpublished_from_review_does_not_freeze_and_from_published_does() -> None:
    chat = make_chat()
    chats = InMemoryChatRepository({chat.event_id: chat})
    events = FakeEventReader({chat.event_id: make_facts(chat.event_id, state="draft")})
    unpublished = _subscribers(chats, events)["events.event.unpublished"]
    payload = {"event_id": chat.event_id, "unpublished_at": NOW}

    _deliver(unpublished, {**payload, "previous_state": "under_review"})
    assert chats.chats[chat.event_id].state == ChatState.OPEN

    _deliver(unpublished, {**payload, "previous_state": "published"})
    assert chats.chats[chat.event_id].frozen_at == NOW


def test_hidden_cancelled_and_data_purged_read_their_times() -> None:
    chat = make_chat()
    chats = InMemoryChatRepository({chat.event_id: chat})
    subscribers = _subscribers(
        chats, FakeEventReader({chat.event_id: make_facts(chat.event_id, state="hidden")})
    )

    _deliver(subscribers["events.event.hidden"], {"event_id": chat.event_id, "hidden_at": NOW})
    _deliver(
        subscribers["events.event.cancelled"], {"event_id": chat.event_id, "cancelled_at": NOW}
    )
    assert chats.chats[chat.event_id].cancelled_at == NOW

    _deliver(subscribers["events.event.data_purged"], {"event_id": chat.event_id, "purged_at": NOW})
    assert chats.chats[chat.event_id].state == ChatState.DELETED
