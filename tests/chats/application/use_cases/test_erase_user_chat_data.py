"""Erasure in chats with doubles (story 19-11; chats.md §2, §6.2; BRQ-09 A11; BRQ-02 S5.3, A8;
Decisions D-CHT-1, D-CHT-50, D-CHT-51). The payloads come from the users event builders, so the
subscribers read the real `users.user.deleted` v2 (with `held_scopes`) and
`users.legal_hold.released` v1 after the outbox JSON conversion."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from app.common.events.envelope import EventEnvelope
from app.common.events.json_safe import to_json_safe
from app.common.events.outbox import DomainEvent
from app.common.events.subscriber import Subscriber
from app.modules.chats.application.subscribers import erasure_subscribers
from app.modules.chats.application.use_cases.erase_user_chat_data import (
    EraseUserChatDataUseCase,
    held_message_ids,
)
from app.modules.chats.domain.entities import ChatMessage, ChatReadMarker
from app.modules.chats.domain.enums import MessageKind, MessageStatus
from app.modules.users.domain.entities import HeldScope
from app.modules.users.domain.events import legal_hold_released_event, user_deleted_event
from tests.chats.fakes import NOW, InMemoryChatRepository, make_chat


def _marker(chat_id: UUID, user_id: UUID) -> ChatReadMarker:
    return ChatReadMarker(chat_id, user_id, uuid4(), NOW, NOW)


def _message(chat_id: UUID, author_id: UUID) -> ChatMessage:
    return ChatMessage(
        id=uuid4(),
        chat_id=chat_id,
        kind=MessageKind.USER,
        author_id=author_id,
        system_event=None,
        text="See you there",
        contains_link=False,
        client_message_id=None,
        status=MessageStatus.SENT,
        created_at=NOW,
    )


def _deliver(subscriber: Subscriber, event: DomainEvent) -> None:
    envelope = EventEnvelope(
        outbox_id=uuid4(),
        name=event.name,
        version=event.version,
        occurred_at=datetime.now(UTC),
        aggregate_type="user",
        aggregate_id=event.aggregate_id,
        aggregate_seq=1,
        payload=to_json_safe(event.payload, "payload"),
    )
    asyncio.run(subscriber.handle(envelope, None))  # type: ignore[arg-type]


def _subscribers(chats: InMemoryChatRepository) -> dict[str, Subscriber]:
    return {item.event_name: item for item in erasure_subscribers(lambda _s: chats)}


def _world() -> tuple[InMemoryChatRepository, UUID, UUID, list[UUID]]:
    chats = InMemoryChatRepository()
    user, other = uuid4(), uuid4()
    chat_ids = [chats.add(make_chat()).id, chats.add(make_chat()).id]
    for chat_id in chat_ids:
        chats.markers[(chat_id, user)] = _marker(chat_id, user)
        chats.markers[(chat_id, other)] = _marker(chat_id, other)
        chats.messages.append(_message(chat_id, user))
    return chats, user, other, chat_ids


def test_the_subscribers_have_stable_names_and_versions() -> None:
    built = erasure_subscribers(lambda _s: InMemoryChatRepository())

    assert [(s.name, s.event_name, s.event_version) for s in built] == [
        ("chats.erase_on_user_deleted", "users.user.deleted", 2),
        ("chats.release_on_legal_hold_released", "users.legal_hold.released", 1),
    ]


def test_user_deleted_v2_with_held_scopes_deletes_only_the_users_markers_and_keeps_messages() -> (
    None
):
    chats, user, other, chat_ids = _world()
    messages_before = list(chats.messages)
    held = HeldScope(uuid4(), "chats", "message", (messages_before[0].id,))
    foreign = HeldScope(uuid4(), "media", "media", (uuid4(),))
    event = user_deleted_event(
        user_id=user, deleted_at=NOW + timedelta(days=20), held_scopes=[held, foreign]
    )

    _deliver(_subscribers(chats)["users.user.deleted"], event)

    assert set(chats.markers) == {(chat_id, other) for chat_id in chat_ids}
    assert chats.messages == messages_before


def test_a_repeated_user_deleted_changes_nothing_more() -> None:
    chats, user, other, chat_ids = _world()
    use_case = EraseUserChatDataUseCase(chats)

    assert asyncio.run(use_case.erase(user, [])) == 2
    assert asyncio.run(use_case.erase(user, [])) == 0
    assert set(chats.markers) == {(chat_id, other) for chat_id in chat_ids}


def test_legal_hold_released_for_chats_or_another_module_changes_nothing_stored() -> None:
    chats, user, _other, _chat_ids = _world()
    markers_before, messages_before = dict(chats.markers), list(chats.messages)
    subscriber = _subscribers(chats)["users.legal_hold.released"]

    for module in ("chats", "invitations"):
        scope = HeldScope(uuid4(), module, "message", (messages_before[0].id,))
        event = legal_hold_released_event(user_id=user, scope=scope, released_at=NOW)
        _deliver(subscriber, event)
        _deliver(subscriber, event)

    assert chats.markers == markers_before
    assert chats.messages == messages_before


def test_held_message_ids_reads_only_the_chats_scopes() -> None:
    ours, theirs = uuid4(), uuid4()

    assert held_message_ids(
        [
            {"module": "chats", "object_ids": [str(ours)]},
            {"module": "media", "object_ids": [str(theirs)]},
            {"module": "chats", "object_ids": []},
        ]
    ) == frozenset({ours})
