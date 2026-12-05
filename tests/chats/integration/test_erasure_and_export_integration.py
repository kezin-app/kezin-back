"""Erasure, held scopes and the personal data export of chats on PostgreSQL (story 19-11;
chats.md §2, §5.1, §6.2; BRQ-09 A11; BRQ-02 S5.3, S6.1, A8, R8; BR-141; AD-4; Decisions
D-CHT-1, D-CHT-50 to D-CHT-52).

`users.user.deleted` v2 is the payload of the users event builder with `held_scopes`; the real
worker delivers it to the subscribers `build_subscribers()` binds. The export provider is the one
`get_export_providers()` binds, on its own session."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.common.events.outbox import DomainEvent
from app.core import dependencies
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import (
    ChatMessageModel,
    ChatModel,
    ChatReadMarkerModel,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyChatRepository,
)
from app.modules.chats.public.personal_data_export_reader import ChatsPersonalDataExportReader
from app.modules.users.domain.entities import HeldScope
from app.modules.users.domain.events import legal_hold_released_event, user_deleted_event
from tests.factories.events import seed_event
from tests.integration_helpers import run_db_operation
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

BASE = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _seed_chat(organizer_id: UUID) -> UUID:
    async def operation(session: Any) -> UUID:
        event = await seed_event(session, organizer_id=organizer_id, title="Board games night")
        chat = ChatModel(
            event_id=event.id,
            organizer_id=organizer_id,
            event_end_at=event.end_at,
            read_only_at=event.end_at + timedelta(days=7),
        )
        session.add(chat)
        await session.commit()
        return chat.id

    return run_db_operation(operation)


def _seed_messages(chat_id: UUID, rows: list[dict[str, Any]]) -> list[UUID]:
    async def operation(session: Any) -> list[UUID]:
        models = [ChatMessageModel(chat_id=chat_id, **row) for row in rows]
        session.add_all(models)
        await session.commit()
        return [model.id for model in models]

    return run_db_operation(operation)


def _user_message(author_id: UUID, minutes: int, **values: Any) -> dict[str, Any]:
    return {
        "kind": "user",
        "author_id": author_id,
        "text": f"Message {minutes}",
        "created_at": BASE + timedelta(minutes=minutes),
        **values,
    }


def _seed_marker(chat_id: UUID, user_id: UUID, message_id: UUID, minutes: int) -> None:
    async def operation(session: Any) -> None:
        session.add(
            ChatReadMarkerModel(
                chat_id=chat_id,
                user_id=user_id,
                last_read_message_id=message_id,
                last_read_created_at=BASE + timedelta(minutes=minutes),
                updated_at=BASE + timedelta(minutes=minutes, seconds=30),
            )
        )
        await session.commit()

    run_db_operation(operation)


def _markers() -> set[tuple[UUID, UUID]]:
    async def operation(session: Any) -> set[tuple[UUID, UUID]]:
        rows = await session.execute(
            select(ChatReadMarkerModel.chat_id, ChatReadMarkerModel.user_id)
        )
        return {(chat_id, user_id) for chat_id, user_id in rows}

    return run_db_operation(operation)


def _messages(*ids: UUID) -> list[tuple[UUID, UUID | None, str | None, str]]:
    async def operation(session: Any) -> list[tuple[UUID, UUID | None, str | None, str]]:
        rows = await session.execute(
            select(
                ChatMessageModel.id,
                ChatMessageModel.author_id,
                ChatMessageModel.text,
                ChatMessageModel.status,
            )
            .where(ChatMessageModel.id.in_(ids))
            .order_by(ChatMessageModel.created_at)
        )
        return [tuple(row) for row in rows]

    return run_db_operation(operation)


def _deliver(settings: Any, *events: DomainEvent) -> None:
    async def run() -> None:
        async with OutboxHarness(
            settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            for event in events:
                await harness.emit(
                    event.aggregate_id,
                    name=event.name,
                    version=event.version,
                    payload=event.payload,
                )
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(run())


def test_user_deleted_v2_with_held_scopes_deletes_the_markers_and_keeps_every_message(
    integration_settings: Any,
) -> None:
    erased, organizer, other = uuid4(), uuid4(), uuid4()
    first, second = _seed_chat(organizer), _seed_chat(other)
    held_id, kept_id, other_id = _seed_messages(
        first,
        [_user_message(erased, 1), _user_message(erased, 2), _user_message(other, 3)],
    )
    (second_id,) = _seed_messages(second, [_user_message(erased, 4)])
    _seed_marker(first, erased, other_id, 3)
    _seed_marker(second, erased, second_id, 4)
    _seed_marker(first, other, kept_id, 2)
    before = _messages(held_id, kept_id, other_id, second_id)
    scope = HeldScope(uuid4(), "chats", "message", (held_id,))
    deleted = user_deleted_event(
        user_id=erased,
        deleted_at=BASE + timedelta(days=21),
        held_scopes=[scope, HeldScope(uuid4(), "media", "media", (uuid4(),))],
    )

    _deliver(integration_settings, deleted)

    markers = _markers()
    assert (first, other) in markers
    assert not {(first, erased), (second, erased)} & markers
    assert _messages(held_id, kept_id, other_id, second_id) == before

    released = legal_hold_released_event(
        user_id=erased, scope=scope, released_at=BASE + timedelta(days=60)
    )
    _deliver(integration_settings, released, deleted)

    assert _messages(held_id, kept_id, other_id, second_id) == before
    assert (first, other) in _markers()


def test_delete_read_markers_of_user_removes_only_that_users_rows() -> None:
    user, other = uuid4(), uuid4()
    chat = _seed_chat(uuid4())
    (message_id,) = _seed_messages(chat, [_user_message(other, 1)])
    _seed_marker(chat, user, message_id, 1)
    _seed_marker(chat, other, message_id, 1)

    async def operation(session: Any) -> tuple[int, int]:
        repository = SqlAlchemyChatRepository(session)
        first = await repository.delete_read_markers_of_user(user)
        second = await repository.delete_read_markers_of_user(user)
        await session.commit()
        return first, second

    assert run_db_operation(operation) == (1, 0)
    markers = _markers()
    assert (chat, other) in markers and (chat, user) not in markers


def test_the_bound_export_provider_gives_only_the_users_own_messages_and_markers() -> None:
    user, organizer, other = uuid4(), uuid4(), uuid4()
    hosted, joined = _seed_chat(user), _seed_chat(organizer)
    own_hosted, _theirs = _seed_messages(
        hosted, [_user_message(user, 1), _user_message(other, 2, text="Their words")]
    )
    removed, _system = _seed_messages(
        joined,
        [
            _user_message(
                user,
                3,
                status="removed_by_moderator",
                removed_at=BASE + timedelta(hours=1),
                moderation_case_id=uuid4(),
                removed_by_staff_id=uuid4(),
            ),
            {
                "kind": "system",
                "system_event": "event_cancelled",
                "created_at": BASE + timedelta(minutes=4),
            },
        ],
    )
    _seed_marker(joined, user, removed, 3)
    _seed_marker(joined, other, removed, 3)
    providers = dependencies.build_export_providers()
    provider = providers["chats"]
    assert isinstance(provider, ChatsPersonalDataExportReader)

    section = asyncio.run(provider.export_user_data(user))

    hosted_event, joined_event = _event_ids(hosted, joined)
    assert section == {
        "chat_messages": [
            {
                "event_id": str(hosted_event),
                "role": "organizer",
                "text": "Message 1",
                "contains_link": False,
                "status": "sent",
                "created_at": (BASE + timedelta(minutes=1)).isoformat(),
                "hidden_at": None,
                "removed_at": None,
            },
            {
                "event_id": str(joined_event),
                "role": "participant",
                "text": "Message 3",
                "contains_link": False,
                "status": "removed_by_moderator",
                "created_at": (BASE + timedelta(minutes=3)).isoformat(),
                "hidden_at": None,
                "removed_at": (BASE + timedelta(hours=1)).isoformat(),
            },
        ],
        "chat_read_markers": [
            {
                "event_id": str(joined_event),
                "role": "participant",
                "last_read_at": (BASE + timedelta(minutes=3)).isoformat(),
                "updated_at": (BASE + timedelta(minutes=3, seconds=30)).isoformat(),
            }
        ],
    }
    exported = str(section)
    assert str(other) not in exported and str(organizer) not in exported
    assert "Their words" not in exported and str(own_hosted) not in exported
    assert asyncio.run(provider.export_user_data(uuid4())) == {
        "chat_messages": [],
        "chat_read_markers": [],
    }


def _event_ids(*chat_ids: UUID) -> list[UUID]:
    async def operation(session: Any) -> list[UUID]:
        return [(await session.get(ChatModel, chat_id)).event_id for chat_id in chat_ids]

    return run_db_operation(operation)
