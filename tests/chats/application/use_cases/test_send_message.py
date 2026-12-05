"""`SendMessageUseCase` with doubles (story 19-5; BRQ-09 S1, A3-A7, R2-R4, AC1, AC5-AC7)."""

import asyncio
import logging
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.modules.chats.application.dto import SendMessageCommand
from app.modules.chats.application.mappers.chat_message_mapper import utc_text
from app.modules.chats.application.use_cases.send_message import (
    SendMessageUseCase,
    SendRateLimit,
)
from app.modules.chats.domain.entities import Chat, ChatMessage, ChatReadMarker
from app.modules.chats.domain.enums import ChatState, MessageKind, MessageStatus
from app.modules.chats.domain.exceptions import (
    ChatMembersOnlyError,
    ChatMessageInvalidLengthError,
    ChatNotFoundError,
    ChatRateLimitedError,
    ChatReadOnlyError,
)
from tests.chats.fakes import (
    NOW,
    FakeBlocks,
    FakeCompletion,
    FakeMembership,
    FakeOutbox,
    FakePeople,
    FakeRealtimeStore,
    FakeUnitOfWork,
    InMemoryChatRepository,
    make_chat,
)

LIMIT = SendRateLimit(limit=10, window=timedelta(minutes=1), pause=timedelta(seconds=60))
SECRET_TEXT = "meet at the north gate"


@dataclass
class _World:
    chat: Chat = field(default_factory=make_chat)
    participant: UUID = field(default_factory=uuid4)
    other: UUID = field(default_factory=uuid4)
    log: list[str] = field(default_factory=list)
    chats: InMemoryChatRepository = field(default_factory=InMemoryChatRepository)
    memberships: FakeMembership = field(default_factory=FakeMembership)
    blocks: FakeBlocks = field(default_factory=FakeBlocks)
    outbox: FakeOutbox = field(default_factory=FakeOutbox)
    realtime: FakeRealtimeStore = field(default_factory=FakeRealtimeStore)

    def __post_init__(self) -> None:
        self.chats.add(self.chat)
        self.memberships.going |= {
            (self.chat.event_id, self.participant),
            (self.chat.event_id, self.other),
        }
        self.realtime.log = self.log
        self.unit_of_work = FakeUnitOfWork(self.log)
        self.completion = FakeCompletion(self.log)

    def send(
        self, author: UUID, text: str = SECRET_TEXT, key: UUID | None = None
    ) -> dict[str, Any]:
        use_case = SendMessageUseCase(
            self.chats,
            self.memberships,
            self.blocks,
            FakePeople(),
            self.realtime,
            self.outbox,
            self.unit_of_work,
            LIMIT,
            clock=lambda: NOW,
        )
        command = SendMessageCommand(self.chat.id, key or uuid4(), text)
        return asyncio.run(use_case.execute(author, command, self.completion))

    def set_chat(self, **values: Any) -> None:
        self.chat = replace(self.chat, **values)
        self.chats.add(self.chat)

    @property
    def payload(self) -> Any:
        (event,) = self.outbox.events
        return event.payload


def _frames(world: _World, frame_type: str) -> dict[UUID, Any]:
    return {f.user_id: f.frame for f in world.realtime.published if f.frame["type"] == frame_type}


def test_a_participant_message_is_stored_emitted_recorded_and_committed_before_the_fan_out() -> (
    None
):
    world = _World()
    key = uuid4()

    body = world.send(world.participant, f"  {SECRET_TEXT}  ", key)

    (message,) = world.chats.messages
    assert message.kind == MessageKind.USER
    assert message.status == MessageStatus.SENT
    assert message.author_id == world.participant
    assert message.text == SECRET_TEXT
    assert message.client_message_id == key
    assert message.created_at == NOW
    assert body["client_message_id"] == str(key)
    assert body["message"] == {
        "kind": "user",
        "message_id": str(message.id),
        "chat_id": str(world.chat.id),
        "author": {
            "user_id": str(world.participant),
            "display_name": f"User {str(world.participant)[:4]}",
            "avatar": None,
            "is_deleted": False,
        },
        "author_is_organizer": False,
        "is_own": True,
        "text": SECRET_TEXT,
        "contains_link": False,
        "created_at": utc_text(NOW),
    }
    assert world.completion.recorded is not None
    assert world.completion.recorded.status_code == 200  # the replay status (D-CHT-22)
    assert world.completion.recorded.body == body
    assert world.log == ["rate", "presence", "record", "commit", "publish"]


def test_the_event_lists_every_other_member_without_a_live_socket_on_the_chat() -> None:
    world = _World()
    world.realtime.present = {world.other}

    world.send(world.participant)

    (event,) = world.outbox.events
    (message,) = world.chats.messages
    assert event.name == "chats.message.sent"
    assert event.version == 1
    assert event.aggregate_id == message.id
    assert world.payload == {
        "message_id": message.id,
        "chat_id": world.chat.id,
        "event_id": world.chat.event_id,
        "author_id": world.participant,
        "preview": SECRET_TEXT,
        "offline_recipient_ids": [world.chat.organizer_id],
        "created_at": NOW,
    }


def test_the_preview_is_cut_at_60_characters_and_carries_no_author_name() -> None:
    world = _World()

    world.send(world.participant, "x" * 200)

    assert world.payload["preview"] == "x" * 60
    assert set(world.payload) == {
        "message_id",
        "chat_id",
        "event_id",
        "author_id",
        "preview",
        "offline_recipient_ids",
        "created_at",
    }


def test_the_organizer_message_carries_the_organizer_label() -> None:
    world = _World()

    body = world.send(world.chat.organizer_id)

    assert body["message"]["author_is_organizer"] is True
    assert sorted(world.payload["offline_recipient_ids"]) == sorted(
        [world.participant, world.other]
    )


def test_a_link_is_flagged_and_kept_as_plain_text() -> None:
    world = _World()

    body = world.send(world.participant, "see https://kezin.kz/e/1 please")

    assert body["message"]["contains_link"] is True
    assert body["message"]["text"] == "see https://kezin.kz/e/1 please"


def test_created_at_follows_the_previous_message_by_one_microsecond() -> None:
    world = _World()
    previous = NOW + timedelta(seconds=5)
    world.chats.messages.append(
        ChatMessage(
            id=uuid4(),
            chat_id=world.chat.id,
            kind=MessageKind.SYSTEM,
            author_id=None,
            system_event=None,
            text=None,
            contains_link=False,
            client_message_id=None,
            status=MessageStatus.SENT,
            created_at=previous,
        )
    )

    world.send(world.participant)

    assert world.chats.messages[-1].created_at == previous + timedelta(microseconds=1)


def test_the_fan_out_reaches_the_author_and_members_except_those_who_blocked_the_author() -> None:
    world = _World()
    world.blocks.pairs.add((world.other, world.participant))  # other blocked the author
    world.blocks.pairs.add((world.participant, world.chat.organizer_id))  # irrelevant direction
    world.realtime.connected = {world.chat.organizer_id, world.other}
    world.chats.unread = 3
    world.chats.markers[(world.chat.id, world.chat.organizer_id)] = ChatReadMarker(
        chat_id=world.chat.id,
        user_id=world.chat.organizer_id,
        last_read_message_id=uuid4(),
        last_read_created_at=NOW - timedelta(hours=1),
        updated_at=NOW,
    )

    world.send(world.participant)

    created = _frames(world, "message_created")
    assert set(created) == {world.participant, world.chat.organizer_id}
    assert created[world.participant]["message"]["is_own"] is True
    assert created[world.chat.organizer_id]["message"]["is_own"] is False
    assert created[world.chat.organizer_id]["chat_id"] == str(world.chat.id)
    unread = _frames(world, "unread_changed")
    assert unread == {
        world.chat.organizer_id: {
            "type": "unread_changed",
            "chat_id": str(world.chat.id),
            "event_id": str(world.chat.event_id),
            "unread_count": 3,
        }
    }
    (query,) = world.chats.unread_queries
    assert query.user_id == world.chat.organizer_id
    assert query.after == NOW - timedelta(hours=1)
    assert query.excluded_author_ids == frozenset()
    # N9 is decided by notifications: a blocker stays in the offline list (_events.md).
    assert world.other in world.payload["offline_recipient_ids"]


def test_a_missing_or_deleted_chat_is_not_found_and_writes_nothing() -> None:
    world = _World()
    world.set_chat(state=ChatState.DELETED)

    with pytest.raises(ChatNotFoundError):
        world.send(world.participant)

    assert world.chats.messages == []
    assert world.log == []


def test_a_non_member_is_refused_before_the_state_is_considered() -> None:
    world = _World()
    world.set_chat(state=ChatState.READ_ONLY)

    with pytest.raises(ChatMembersOnlyError):
        world.send(uuid4())

    assert world.chats.messages == []


@pytest.mark.parametrize(
    "values",
    [
        {"state": ChatState.READ_ONLY, "read_only_since": NOW},
        {"state": ChatState.READ_ONLY, "frozen_at": NOW},
    ],
    ids=["read_only", "frozen"],
)
def test_a_read_only_or_frozen_chat_refuses_the_message(values: dict[str, Any]) -> None:
    world = _World()
    world.set_chat(**values)

    with pytest.raises(ChatReadOnlyError):
        world.send(world.participant)

    assert world.chats.messages == []
    assert world.realtime.rate_hits == []


@pytest.mark.parametrize("text", ["   ", "\n\t ", "y" * 2001])
def test_a_blank_or_too_long_text_is_invalid_and_spends_no_rate(text: str) -> None:
    world = _World()

    with pytest.raises(ChatMessageInvalidLengthError):
        world.send(world.participant, text)

    assert world.realtime.rate_hits == []
    assert world.chats.messages == []


def test_a_rate_limited_send_carries_retry_at_and_writes_nothing() -> None:
    world = _World()
    world.realtime.retry_at = NOW + timedelta(seconds=60)

    with pytest.raises(ChatRateLimitedError) as raised:
        world.send(world.participant)

    assert raised.value.retry_at == NOW + timedelta(seconds=60)
    assert raised.value.details == {"retry_at": NOW + timedelta(seconds=60)}
    assert world.chats.messages == []
    assert world.outbox.events == []
    assert "commit" not in world.log


def _recent_messages(world: _World, author: UUID, count: int) -> None:
    for index in range(count):
        world.chats.messages.append(
            ChatMessage(
                id=uuid4(),
                chat_id=uuid4(),  # the limit spans all chats (D-19)
                kind=MessageKind.USER,
                author_id=author,
                system_event=None,
                text="earlier",
                contains_link=False,
                client_message_id=uuid4(),
                status=MessageStatus.SENT,
                created_at=NOW - timedelta(seconds=50 - index),
            )
        )


def test_with_redis_down_the_limit_falls_back_to_the_stored_messages(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = _World()
    world.realtime.fail_rate = True
    _recent_messages(world, world.participant, 10)

    with caplog.at_level(logging.WARNING), pytest.raises(ChatRateLimitedError) as raised:
        world.send(world.participant)

    # The oldest of the ten leaves the window 60 s after it was sent.
    assert raised.value.retry_at == NOW - timedelta(seconds=50) + timedelta(minutes=1)
    assert "chat_send_rate_fallback" in caplog.text


def test_with_redis_down_a_tenth_message_still_passes_the_fallback() -> None:
    world = _World()
    world.realtime.fail_rate = True
    world.realtime.fail_presence = True
    _recent_messages(world, world.participant, 9)

    world.send(world.participant)

    assert world.chats.messages[-1].text == SECRET_TEXT


def test_with_presence_unreadable_every_other_member_is_offline(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = _World()
    world.realtime.present = {world.other}
    world.realtime.fail_presence = True

    with caplog.at_level(logging.WARNING):
        world.send(world.participant)

    assert sorted(world.payload["offline_recipient_ids"]) == sorted(
        [world.chat.organizer_id, world.other]
    )
    assert "chat_presence_unavailable" in caplog.text


def test_a_redis_failure_after_commit_keeps_the_message_and_answers(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = _World()
    world.realtime.fail_publish = True

    with caplog.at_level(logging.DEBUG):
        body = world.send(world.participant)

    assert body["message"]["text"] == SECRET_TEXT
    assert world.unit_of_work.commits == 1
    assert len(world.chats.messages) == 1
    assert "chat_fan_out_failed dependency=redis" in caplog.text
    assert SECRET_TEXT not in caplog.text


def test_an_unexpected_fan_out_failure_after_commit_is_logged_and_the_send_succeeds(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = _World()

    async def broken(pairs: Any) -> frozenset[tuple[UUID, UUID]]:
        raise RuntimeError("blocks down")

    world.blocks.has_blocked_batch = broken  # type: ignore[method-assign]

    with caplog.at_level(logging.ERROR):
        body = world.send(world.participant)

    assert body["message"]["is_own"] is True
    assert world.unit_of_work.commits == 1
    assert "chat_fan_out_failed" in caplog.text
