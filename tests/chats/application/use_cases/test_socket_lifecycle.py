"""The socket use cases of story 19-8: open, refresh, subscribe, unsubscribe, close."""

import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest

from app.common.exceptions.base import ApplicationError, DependencyUnavailableError
from app.modules.chats.application.dto import SocketLimits
from app.modules.chats.application.use_cases.close_socket import CloseSocketUseCase
from app.modules.chats.application.use_cases.open_socket import OpenSocketUseCase
from app.modules.chats.application.use_cases.refresh_socket import RefreshSocketUseCase
from app.modules.chats.application.use_cases.subscribe_chat import SubscribeChatUseCase
from app.modules.chats.application.use_cases.unsubscribe_chat import UnsubscribeChatUseCase
from app.modules.chats.domain.exceptions import ChatMembersOnlyError, ChatSocketRefusedError
from tests.chats.fakes import (
    NOW,
    FakeAccessTokens,
    FakeBlocks,
    FakeEventReader,
    FakeMembership,
    FakeSocketRegistry,
    InMemoryChatRepository,
    make_chat,
    make_facts,
)

LIMITS = SocketLimits(max_sockets_per_user=2, idle_close=timedelta(seconds=90))
TOKEN = "token-of-a-fictional-user"


def _open(tokens: FakeAccessTokens, registry: FakeSocketRegistry, token: str | None = TOKEN):
    use_case = OpenSocketUseCase(tokens, registry, LIMITS, clock=lambda: NOW)
    return asyncio.run(use_case.execute(token, uuid4()))


def _refused_code(call) -> int:
    with pytest.raises(ChatSocketRefusedError) as refused:
        call()
    return refused.value.close_code


def test_an_active_session_opens_a_socket_and_is_registered() -> None:
    tokens, registry = FakeAccessTokens(), FakeSocketRegistry()
    user_id = uuid4()
    claims = tokens.add(TOKEN, user_id)

    opened = _open(tokens, registry)

    assert (opened.user_id, opened.expires_at) == (user_id, claims.expires_at)
    assert len(registry.sockets[user_id]) == 1


def test_a_missing_token_closes_with_4401() -> None:
    assert _refused_code(lambda: _open(FakeAccessTokens(), FakeSocketRegistry(), None)) == 4401


@pytest.mark.parametrize("code", ["INVALID_TOKEN", "TOKEN_EXPIRED", "SESSION_REVOKED"])
def test_a_refused_token_closes_with_4401(code: str) -> None:
    tokens = FakeAccessTokens(errors={TOKEN: ApplicationError(code)})

    assert _refused_code(lambda: _open(tokens, FakeSocketRegistry())) == 4401


@pytest.mark.parametrize(
    "overrides",
    [
        {"scope": "account_restricted", "status": "suspended"},
        {"status": "banned"},
        {"kind": "staff"},
    ],
)
def test_a_restricted_or_staff_session_closes_with_4403(overrides: dict[str, str]) -> None:
    tokens = FakeAccessTokens()
    tokens.add(TOKEN, uuid4(), **overrides)
    registry = FakeSocketRegistry()

    assert _refused_code(lambda: _open(tokens, registry)) == 4403
    assert registry.sockets == {}


def test_a_socket_past_the_limit_closes_with_4429() -> None:
    tokens, registry = FakeAccessTokens(), FakeSocketRegistry()
    tokens.add(TOKEN, uuid4())
    _open(tokens, registry)
    _open(tokens, registry)

    assert _refused_code(lambda: _open(tokens, registry)) == 4429


def test_a_redis_failure_of_the_handshake_propagates() -> None:
    tokens = FakeAccessTokens()
    tokens.add(TOKEN, uuid4())

    with pytest.raises(DependencyUnavailableError):
        _open(tokens, FakeSocketRegistry(fail=True))


def test_refresh_keeps_the_socket_and_its_subscriptions_live() -> None:
    tokens, registry = FakeAccessTokens(), FakeSocketRegistry()
    user_id, connection_id, chat_id = uuid4(), uuid4(), uuid4()
    tokens.add(TOKEN, user_id)
    use_case = RefreshSocketUseCase(tokens, registry, LIMITS, clock=lambda: NOW)

    asyncio.run(use_case.execute(TOKEN, user_id, connection_id, [chat_id]))

    assert registry.refreshed == [
        (user_id, connection_id, frozenset({chat_id}), NOW + timedelta(seconds=90))
    ]


def test_refresh_closes_a_socket_whose_account_left_active() -> None:
    tokens = FakeAccessTokens()
    user_id = uuid4()
    tokens.add(TOKEN, user_id, status="suspended", scope="account_restricted")
    use_case = RefreshSocketUseCase(tokens, FakeSocketRegistry(), LIMITS, clock=lambda: NOW)

    assert _refused_code(lambda: asyncio.run(use_case.execute(TOKEN, user_id, uuid4(), []))) == 4403


def test_refresh_closes_a_socket_whose_token_names_another_user() -> None:
    tokens = FakeAccessTokens()
    tokens.add(TOKEN, uuid4())
    use_case = RefreshSocketUseCase(tokens, FakeSocketRegistry(), LIMITS, clock=lambda: NOW)

    assert _refused_code(lambda: asyncio.run(use_case.execute(TOKEN, uuid4(), uuid4(), []))) == 4401


def test_refresh_survives_a_redis_failure_of_the_registry() -> None:
    tokens = FakeAccessTokens()
    user_id = uuid4()
    tokens.add(TOKEN, user_id)
    use_case = RefreshSocketUseCase(
        tokens, FakeSocketRegistry(fail=True), LIMITS, clock=lambda: NOW
    )

    asyncio.run(use_case.execute(TOKEN, user_id, uuid4(), []))


def _subscribe_world(*, going: tuple = (), fail: bool = False):
    chat = make_chat()
    chats = InMemoryChatRepository()
    chats.add(chat)
    registry = FakeSocketRegistry(fail=fail)
    use_case = SubscribeChatUseCase(
        chats,
        FakeEventReader({chat.event_id: make_facts(chat.event_id, organizer_id=chat.organizer_id)}),
        FakeMembership(going={(chat.event_id, user) for user in going}),
        FakeBlocks(),
        registry,
        LIMITS,
        clock=lambda: NOW,
    )
    return chat, registry, use_case


def test_a_member_subscribes_and_becomes_present() -> None:
    member, connection_id = uuid4(), uuid4()
    chat, registry, use_case = _subscribe_world(going=(member,))

    view = asyncio.run(use_case.execute(member, chat.id, connection_id))

    assert view.chat_id == chat.id
    assert registry.presence[chat.id] == {(member, connection_id)}


def test_a_non_member_cannot_subscribe_and_is_not_present() -> None:
    chat, registry, use_case = _subscribe_world()

    with pytest.raises(ChatMembersOnlyError):
        asyncio.run(use_case.execute(uuid4(), chat.id, uuid4()))

    assert registry.presence == {}


def test_a_subscription_survives_a_redis_failure_of_the_presence() -> None:
    chat, _, use_case = _subscribe_world(fail=True)

    view = asyncio.run(use_case.execute(chat.organizer_id, chat.id, uuid4()))

    assert view.chat_id == chat.id


def test_unsubscribe_and_close_remove_the_socket_entries() -> None:
    user_id, connection_id, chat_id = uuid4(), uuid4(), uuid4()
    registry = FakeSocketRegistry(
        sockets={user_id: {connection_id}}, presence={chat_id: {(user_id, connection_id)}}
    )

    asyncio.run(UnsubscribeChatUseCase(registry).execute(user_id, chat_id, connection_id))
    assert registry.presence[chat_id] == set()

    registry.presence[chat_id].add((user_id, connection_id))
    asyncio.run(CloseSocketUseCase(registry).execute(user_id, connection_id, [chat_id]))
    assert registry.sockets[user_id] == set()
    assert registry.presence[chat_id] == set()


def test_unsubscribe_and_close_survive_a_redis_failure() -> None:
    registry = FakeSocketRegistry(fail=True)

    asyncio.run(UnsubscribeChatUseCase(registry).execute(uuid4(), uuid4(), uuid4()))
    asyncio.run(CloseSocketUseCase(registry).execute(uuid4(), uuid4(), [uuid4()]))
