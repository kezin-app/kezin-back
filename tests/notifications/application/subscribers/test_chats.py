import asyncio
from uuid import uuid4

from app.modules.notifications.application.subscribers.chats import build_chats_subscribers
from app.modules.notifications.domain.enums import NotificationType
from tests.notifications.application.subscribers._reaction_harness import (
    SESSION,
    Harness,
    envelope,
)
from tests.notifications.application.use_cases._reaction_doubles import Events, event_facts

EVENT_ID, CHAT_ID, AUTHOR, USER = uuid4(), uuid4(), uuid4(), uuid4()


def _subscribers(harness: Harness) -> dict[str, object]:
    return {item.event_name: item for item in build_chats_subscribers(harness.deps)}


def _message_event(offline: list[str], preview: str = "hello"):
    return envelope(
        "chats.message.sent",
        1,
        {
            "message_id": str(uuid4()),
            "chat_id": str(CHAT_ID),
            "event_id": str(EVENT_ID),
            "author_id": str(AUTHOR),
            "preview": preview,
            "offline_recipient_ids": offline,
            "created_at": "2026-12-07T07:00:00+00:00",
        },
    )


def _read_event(user_id):
    return envelope(
        "chats.read_marker.moved",
        1,
        {
            "chat_id": str(CHAT_ID),
            "event_id": str(EVENT_ID),
            "user_id": str(user_id),
            "last_read_message_id": str(uuid4()),
            "unread_count": 0,
        },
    )


def test_two_subscribers_with_stable_names() -> None:
    subscribers = build_chats_subscribers(Harness([], Events()).deps)

    assert {(item.name, item.event_name, item.event_version) for item in subscribers} == {
        ("notifications.notify_chat_message", "chats.message.sent", 1),
        ("notifications.mark_chat_read", "chats.read_marker.moved", 1),
    }


def test_a_message_creates_n9_for_the_offline_snapshot_only() -> None:
    harness = Harness([USER, AUTHOR], Events({EVENT_ID: event_facts(EVENT_ID)}))
    subscribers = _subscribers(harness)

    event = _message_event([str(USER)])
    asyncio.run(subscribers["chats.message.sent"].handle(event, SESSION))  # type: ignore[attr-defined]

    [row] = harness.notifications.rows.values()
    assert (row.user_id, row.type, row.source_outbox_id) == (
        USER,
        NotificationType.CHAT_MESSAGE,
        event.outbox_id,
    )
    assert row.params["preview"] == "hello"
    assert row.counts_in_badge is False


def test_a_redelivered_message_creates_no_second_row() -> None:
    harness = Harness([USER, AUTHOR], Events({EVENT_ID: event_facts(EVENT_ID)}))
    subscribers = _subscribers(harness)
    event = _message_event([str(USER)])

    for _ in range(2):
        asyncio.run(subscribers["chats.message.sent"].handle(event, SESSION))  # type: ignore[attr-defined]

    assert len(harness.notifications.rows) == 1


def test_a_read_marker_reads_the_users_n9_of_the_chat() -> None:
    harness = Harness([USER, AUTHOR], Events({EVENT_ID: event_facts(EVENT_ID)}))
    subscribers = _subscribers(harness)
    asyncio.run(
        subscribers["chats.message.sent"].handle(_message_event([str(USER)]), SESSION)  # type: ignore[attr-defined]
    )

    asyncio.run(subscribers["chats.read_marker.moved"].handle(_read_event(USER), SESSION))  # type: ignore[attr-defined]

    assert harness.notifications.chat_read_calls == [(USER, CHAT_ID)]
    assert len(harness.notifications.read) == 1
