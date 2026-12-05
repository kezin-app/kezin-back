"""The chats event declarations against `_events.md`, and the consumed events against what the
events module declares."""

from uuid import uuid4

from app.common.contracts import chats_events, events_events
from app.modules.chats.domain.events import (
    CHATS_EVENTS,
    chat_created_event,
    chat_read_only_event,
)
from app.modules.events.domain import events as emitted
from tests.chats.fakes import make_chat


def test_chats_declares_its_events_with_the_registry_versions() -> None:
    assert {(e.name, e.version) for e in CHATS_EVENTS} == {
        ("chats.chat.created", 1),
        (chats_events.MESSAGE_SENT, chats_events.MESSAGE_SENT_VERSION),
        (chats_events.READ_MARKER_MOVED, chats_events.READ_MARKER_MOVED_VERSION),
        ("chats.chat.read_only", 1),
    }


def test_chat_created_carries_the_payload_event_id_and_the_chat_aggregate() -> None:
    chat = make_chat(event_id=uuid4())

    event = chat_created_event(chat)

    assert (event.name, event.version, event.aggregate_id) == ("chats.chat.created", 1, chat.id)
    assert dict(event.payload) == {
        "chat_id": chat.id,
        "event_id": chat.event_id,
        "created_at": chat.created_at,
    }


def test_the_consumed_event_names_and_versions_match_what_events_declares() -> None:
    declared = {event.name: event.version for event in emitted.EVENTS_EVENTS}

    for name, version in (
        (events_events.EVENT_PUBLISHED, events_events.EVENT_PUBLISHED_VERSION),
        (events_events.EVENT_CHANGED, events_events.EVENT_CHANGED_VERSION),
        (events_events.EVENT_HIDDEN, events_events.EVENT_HIDDEN_VERSION),
        (events_events.EVENT_UNPUBLISHED, events_events.EVENT_UNPUBLISHED_VERSION),
        (events_events.EVENT_CANCELLED, events_events.EVENT_CANCELLED_VERSION),
        (events_events.EVENT_DATA_PURGED, events_events.EVENT_DATA_PURGED_VERSION),
    ):
        assert declared[name] == version, name


def test_chat_read_only_carries_the_chat_the_event_and_the_closing_time() -> None:
    chat = make_chat(event_id=uuid4())

    event = chat_read_only_event(chat)

    assert (event.name, event.version, event.aggregate_id) == ("chats.chat.read_only", 1, chat.id)
    assert dict(event.payload) == {
        "chat_id": chat.id,
        "event_id": chat.event_id,
        "read_only_at": chat.read_only_at,
    }
