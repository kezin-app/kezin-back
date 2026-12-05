"""The chats event declarations against `_events.md`, and the consumed events against what the
events module declares."""

from uuid import uuid4

from app.common.contracts import chats_events, events_events
from app.modules.chats.domain.entities import ChatReadMarker
from app.modules.chats.domain.events import (
    CHATS_EVENTS,
    chat_created_event,
    chat_read_only_event,
    read_marker_moved_event,
)
from app.modules.events.domain import events as emitted
from tests.chats.fakes import NOW, make_chat


def test_chats_declares_its_events_with_the_registry_versions() -> None:
    assert {(e.name, e.version) for e in CHATS_EVENTS} == {
        ("chats.chat.created", 1),
        (chats_events.MESSAGE_SENT, chats_events.MESSAGE_SENT_VERSION),
        (chats_events.READ_MARKER_MOVED, chats_events.READ_MARKER_MOVED_VERSION),
        ("chats.chat.read_only", 1),
        ("chats.message.removed", 1),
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


def test_read_marker_moved_carries_the_registry_payload_on_the_chat_aggregate() -> None:
    marker = ChatReadMarker(
        chat_id=uuid4(),
        user_id=uuid4(),
        last_read_message_id=uuid4(),
        last_read_created_at=NOW,
        updated_at=NOW,
    )
    event_id = uuid4()

    event = read_marker_moved_event(marker, event_id=event_id, unread_count=4)

    assert (event.name, event.version, event.aggregate_id) == (
        "chats.read_marker.moved",
        1,
        marker.chat_id,
    )
    assert dict(event.payload) == {
        "chat_id": marker.chat_id,
        "event_id": event_id,
        "user_id": marker.user_id,
        "last_read_message_id": marker.last_read_message_id,
        "unread_count": 4,
    }


def test_chat_read_only_carries_the_chat_the_event_and_the_closing_time() -> None:
    chat = make_chat(event_id=uuid4())

    event = chat_read_only_event(chat)

    assert (event.name, event.version, event.aggregate_id) == ("chats.chat.read_only", 1, chat.id)
    assert dict(event.payload) == {
        "chat_id": chat.id,
        "event_id": chat.event_id,
        "read_only_at": chat.read_only_at,
    }


def test_message_removed_carries_the_registry_payload_keyed_by_the_message() -> None:
    from app.modules.chats.domain.entities import ChatMessage
    from app.modules.chats.domain.enums import MessageKind, MessageStatus
    from app.modules.chats.domain.events import message_removed_event

    chat = make_chat()
    message = ChatMessage(
        id=uuid4(),
        chat_id=chat.id,
        kind=MessageKind.USER,
        author_id=uuid4(),
        system_event=None,
        text="Hello",
        contains_link=False,
        client_message_id=None,
        status=MessageStatus.SENT,
        created_at=NOW,
    )
    case_id = uuid4()

    event = message_removed_event(
        message, event_id=chat.event_id, case_id=case_id, visibility="hidden", at=NOW
    )

    assert (event.name, event.version, event.aggregate_id) == (
        "chats.message.removed",
        1,
        message.id,
    )
    assert dict(event.payload) == {
        "message_id": message.id,
        "chat_id": chat.id,
        "event_id": chat.event_id,
        "author_id": message.author_id,
        "case_id": case_id,
        "visibility": "hidden",
        "at": NOW,
    }


def test_the_consumed_moderation_events_match_what_reports_declares() -> None:
    from app.common.contracts import reports_events
    from app.modules.reports.domain import events as reports

    declared = {event.name: event.version for event in reports.REPORTS_EVENTS}

    assert declared[reports_events.MODERATION_ACTION_APPLIED] == (
        reports_events.MODERATION_ACTION_APPLIED_VERSION
    )
    assert declared[reports_events.MODERATION_ACTION_REVERTED] == (
        reports_events.MODERATION_ACTION_REVERTED_VERSION
    )


def test_the_consumed_participations_and_blocks_events_match_their_owners() -> None:
    from app.common.contracts import blocks_events, participations_events
    from app.modules.blocks.domain import events as blocks
    from app.modules.participations.domain import events as participations

    declared = {
        event.name: event.version
        for event in (*blocks.BLOCKS_EVENTS, *participations.PARTICIPATIONS_EVENTS)
    }

    for name, version in (
        (blocks_events.BLOCK_CREATED, blocks_events.BLOCK_CREATED_VERSION),
        (blocks_events.BLOCK_REMOVED, blocks_events.BLOCK_REMOVED_VERSION),
        (
            participations_events.PARTICIPATION_JOINED,
            participations_events.PARTICIPATION_JOINED_VERSION,
        ),
        (
            participations_events.PARTICIPATION_ENDED,
            participations_events.PARTICIPATION_ENDED_VERSION,
        ),
    ):
        assert declared[name] == version
