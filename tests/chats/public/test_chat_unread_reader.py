"""`ChatsChatUnreadReader` with doubles and its binding (story 19-6; `_ports.md` ChatUnreadReader;
BRQ-08 S1 step 3, R7, AC12, AC13; BRQ-09 R8, AC11; Decisions D-CHT-2, D-CHT-12, D-CHT-29)."""

import asyncio
from dataclasses import replace
from uuid import uuid4

from app.common.contracts.chat_unread import ChatState, ChatUnreadInfo
from app.core import dependencies
from app.modules.chats.domain.enums import ChatState as StoredChatState
from app.modules.chats.public.chat_unread_reader import ChatsChatUnreadReader
from tests.chats.fakes import NOW, FakeBlocks, InMemoryChatRepository, make_chat


def test_open_chats_count_read_only_and_frozen_report_zero_and_missing_or_deleted_have_no_entry() -> (
    None
):
    user, blocked = uuid4(), uuid4()
    chats = InMemoryChatRepository()
    open_chat = chats.add(make_chat())
    quiet = chats.add(make_chat())
    read_only = chats.add(make_chat(state=StoredChatState.READ_ONLY, read_only_since=NOW))
    frozen = chats.add(make_chat(frozen_at=NOW))
    deleted = chats.add(make_chat(state=StoredChatState.DELETED, deleted_at=NOW))
    chats.unread_by_chat = {open_chat.id: 3, read_only.id: 7, frozen.id: 2}
    no_chat = uuid4()
    blocks = FakeBlocks({(user, blocked)})

    unread = asyncio.run(
        ChatsChatUnreadReader(chats, blocks).get_unread(
            user,
            [
                open_chat.event_id,
                quiet.event_id,
                read_only.event_id,
                frozen.event_id,
                deleted.event_id,
                no_chat,
                open_chat.event_id,
            ],
        )
    )

    assert unread == {
        open_chat.event_id: ChatUnreadInfo(open_chat.event_id, open_chat.id, ChatState.OPEN, 3),
        quiet.event_id: ChatUnreadInfo(quiet.event_id, quiet.id, ChatState.OPEN, 0),
        read_only.event_id: ChatUnreadInfo(
            read_only.event_id, read_only.id, ChatState.READ_ONLY, 0
        ),
        frozen.event_id: ChatUnreadInfo(frozen.event_id, frozen.id, ChatState.READ_ONLY, 0),
    }
    (query,) = chats.batch_unread_queries
    assert query == (user, frozenset({open_chat.id, quiet.id}), frozenset({blocked}))


def test_no_open_chat_reads_no_count_and_no_block() -> None:
    chats = InMemoryChatRepository()
    read_only = chats.add(replace(make_chat(), state=StoredChatState.READ_ONLY))

    reader = ChatsChatUnreadReader(chats, FakeBlocks())

    assert asyncio.run(reader.get_unread(uuid4(), [])) == {}
    assert (
        asyncio.run(reader.get_unread(uuid4(), [read_only.event_id]))[
            read_only.event_id
        ].unread_count
        == 0
    )
    assert chats.batch_unread_queries == []


def test_the_port_is_bound_to_the_chats_reader_and_no_plans_interim_remains() -> None:
    reader = dependencies.get_chat_unread_reader(session=object())  # type: ignore[arg-type]

    assert type(reader) is ChatsChatUnreadReader
    assert not hasattr(dependencies, "EmptyChatUnreadReader")
