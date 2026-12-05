import asyncio
from uuid import uuid4

import pytest

from app.modules.chats.application.operations.resolve_chat_role_operation import (
    resolve_chat_role,
)
from app.modules.chats.domain.enums import ChatMemberRole
from app.modules.chats.domain.exceptions import ChatMembersOnlyError
from tests.chats.fakes import FakeMembership, make_chat


def test_the_organizer_is_a_member_without_a_participation_read() -> None:
    chat = make_chat()
    memberships = FakeMembership()

    role = asyncio.run(resolve_chat_role(chat, chat.organizer_id, memberships))

    assert role == ChatMemberRole.ORGANIZER
    assert memberships.calls == []


def test_a_going_participant_is_a_participant() -> None:
    chat, user = make_chat(), uuid4()
    memberships = FakeMembership(going={(chat.event_id, user)})

    assert asyncio.run(resolve_chat_role(chat, user, memberships)) == ChatMemberRole.PARTICIPANT
    assert memberships.calls == [(chat.event_id, user)]


def test_anyone_else_gets_members_only() -> None:
    chat, user = make_chat(), uuid4()
    memberships = FakeMembership(going={(uuid4(), user), (chat.event_id, uuid4())})

    with pytest.raises(ChatMembersOnlyError) as error:
        asyncio.run(resolve_chat_role(chat, user, memberships))

    assert error.value.code == "CHAT_MEMBERS_ONLY"
