"""`GET /v1/chats/{chat_id}/messages` through the real app, the real participations, blocks and
people readers and the migrated tables (story 19-4; BRQ-09 S1 step 4, A2, A3, A11, R2, R4, AC4,
AC7, AC10; Q-CHATS-4). The calls are the ones the mobile client makes (spec-109-1)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import (
    ChatMessageModel,
    ChatModel,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationModel,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.factories.events import seed_event
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)

pytestmark = pytest.mark.integration

BASE = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _seed_chat(organizer_id: UUID, **chat_values: Any) -> tuple[UUID, UUID]:
    async def operation(session: Any) -> tuple[UUID, UUID]:
        event = await seed_event(session, organizer_id=organizer_id, title="Board games night")
        chat = ChatModel(
            event_id=event.id,
            organizer_id=organizer_id,
            event_end_at=event.end_at,
            read_only_at=event.end_at + timedelta(days=7),
            **chat_values,
        )
        session.add(chat)
        await session.commit()
        return event.id, chat.id

    return run_db_operation(operation)


def _seed_going(event_id: UUID, user_id: UUID, status: str = "going") -> None:
    async def operation(session: Any) -> None:
        session.add(
            ParticipationModel(
                event_id=event_id,
                user_id=user_id,
                status=status,
                join_path="open",
                joined_at=BASE,
                left_at=BASE + timedelta(hours=1) if status == "left" else None,
                end_reason="self" if status == "left" else None,
                created_at=BASE,
            )
        )
        await session.commit()

    run_db_operation(operation)


def _seed_messages(chat_id: UUID, *rows: dict[str, Any]) -> list[UUID]:
    async def operation(session: Any) -> list[UUID]:
        models = [ChatMessageModel(id=uuid4(), chat_id=chat_id, **row) for row in rows]
        session.add_all(models)
        await session.commit()
        return [model.id for model in models]

    return run_db_operation(operation)


def _user_message(author: UUID, seconds: int, **values: Any) -> dict[str, Any]:
    return {
        "kind": "user",
        "author_id": author,
        "text": f"message {seconds}",
        "created_at": BASE + timedelta(seconds=seconds, microseconds=123),
        **values,
    }


def _seed_block(blocker: UUID, blocked: UUID) -> None:
    async def operation(session: Any) -> None:
        session.add(BlockModel(blocker_id=blocker, blocked_id=blocked, created_at=BASE))
        await session.commit()

    run_db_operation(operation)


def _mark_deleted(user_id: UUID) -> None:
    async def operation(session: Any) -> None:
        await session.execute(
            update(UserModel).where(UserModel.id == user_id).values(status="deletion_requested")
        )
        await session.commit()

    run_db_operation(operation)


def _history(
    client: TestClient,
    user: AuthenticatedUser,
    chat_id: UUID | str,
    *,
    language: str = "en",
    **params: Any,
) -> Any:
    query = {"limit": 50, "sorting_method": "desc", "sort_key": "created_at", **params}
    headers = {**auth_headers(user.access_token), "Accept-Language": language}
    return client.get(f"/v1/chats/{chat_id}/messages", params=query, headers=headers)


def _users(client: TestClient, settings: Any, count: int) -> list[AuthenticatedUser]:
    return [create_authenticated_user(client, settings) for _ in range(count)]


def test_the_client_opens_the_latest_page_and_walks_back_without_gaps(
    integration_client: TestClient, integration_settings: Any
) -> None:
    organizer, member = _users(integration_client, integration_settings, 2)
    event_id, chat_id = _seed_chat(organizer.id)
    _seed_going(event_id, member.id)
    ids = _seed_messages(
        chat_id,
        *(_user_message(organizer.id if i % 2 else member.id, i) for i in range(60)),
    )

    first = _history(integration_client, member, chat_id)
    assert first.status_code == 200, first.text
    body = first.json()
    assert_matches_contract_schema(body, "ChatMessagePageResponse")
    assert [item["message_id"] for item in body["items"]] == [str(i) for i in reversed(ids[10:])]
    assert body["pagination"]["has_next"] is True
    assert body["pagination"]["total_items"] == 60

    # The client sends the oldest loaded `created_at` back as an ISO string (microseconds kept).
    older = _history(
        integration_client,
        member,
        chat_id,
        before_created_at=body["items"][-1]["created_at"],
    ).json()
    assert [item["message_id"] for item in older["items"]] == [str(i) for i in reversed(ids[:10])]
    assert older["pagination"]["has_next"] is False

    # Catch-up after a reconnect: everything strictly after the newest known, oldest first.
    newer = _history(
        integration_client,
        organizer,
        chat_id,
        sorting_method="asc",
        after_created_at=body["items"][3]["created_at"],
    ).json()
    assert [item["message_id"] for item in newer["items"]] == [str(i) for i in ids[57:]]


def test_items_render_by_kind_with_authors_and_localized_system_text(
    integration_client: TestClient, integration_settings: Any
) -> None:
    organizer, me, other, erased = _users(integration_client, integration_settings, 4)
    event_id, chat_id = _seed_chat(organizer.id)
    for user in (me, other, erased):
        _seed_going(event_id, user.id)
    _mark_deleted(erased.id)
    by_organizer, by_me, removed, by_erased, system = _seed_messages(
        chat_id,
        _user_message(organizer.id, 1, text="see https://example.com", contains_link=True),
        _user_message(me.id, 2),
        _user_message(other.id, 3, text="secret", status="removed_by_moderator", removed_at=BASE),
        _user_message(erased.id, 4),
        {"kind": "system", "system_event": "event_cancelled", "created_at": BASE.replace(hour=13)},
    )

    response = _history(integration_client, me, chat_id, sorting_method="asc")

    assert response.status_code == 200, response.text
    assert "secret" not in response.text
    body = response.json()
    assert_matches_contract_schema(body, "ChatMessagePageResponse")
    first, second, third, fourth, fifth = body["items"]
    assert first["message_id"] == str(by_organizer)
    assert first["kind"] == "user"
    assert first["author"]["user_id"] == str(organizer.id)
    assert first["author_is_organizer"] is True
    assert first["is_own"] is False
    assert first["text"] == "see https://example.com"
    assert first["contains_link"] is True
    assert (second["message_id"], second["is_own"], second["author_is_organizer"]) == (
        str(by_me),
        True,
        False,
    )
    assert third == {
        "kind": "removed_by_moderator",
        "message_id": str(removed),
        "chat_id": str(chat_id),
        "author": third["author"],
        "is_own": False,
        "created_at": third["created_at"],
    }
    assert fourth["message_id"] == str(by_erased)
    assert fourth["author"]["is_deleted"] is True
    assert fourth["author"]["display_name"] == "Deleted user"
    assert fourth["author"]["avatar"] is None
    assert fifth["message_id"] == str(system)
    assert (fifth["kind"], fifth["system_event"], fifth["text"]) == (
        "system",
        "event_cancelled",
        "Event cancelled",
    )
    russian = _history(integration_client, me, chat_id, sorting_method="asc", language="ru")
    assert russian.json()["items"][4]["text"] == "Событие отменено"


def test_hidden_messages_are_gone_for_everyone_and_blocked_authors_for_the_blocker(
    integration_client: TestClient, integration_settings: Any
) -> None:
    organizer, me, blocked = _users(integration_client, integration_settings, 3)
    event_id, chat_id = _seed_chat(organizer.id)
    _seed_going(event_id, me.id)
    _seed_going(event_id, blocked.id)
    _seed_block(me.id, blocked.id)
    sent, hidden, by_blocked = _seed_messages(
        chat_id,
        _user_message(organizer.id, 1),
        _user_message(me.id, 2, status="hidden_pending_review", hidden_at=BASE),
        _user_message(blocked.id, 3),
    )

    mine = _history(integration_client, me, chat_id).json()
    theirs = _history(integration_client, blocked, chat_id).json()

    assert [item["message_id"] for item in mine["items"]] == [str(sent)]
    assert mine["pagination"]["total_items"] == 1
    assert [item["message_id"] for item in theirs["items"]] == [str(by_blocked), str(sent)]
    assert str(hidden) not in str(mine) + str(theirs)


def test_messages_of_a_participant_who_left_stay_and_a_read_only_chat_is_readable(
    integration_client: TestClient, integration_settings: Any
) -> None:
    organizer, gone = _users(integration_client, integration_settings, 2)
    event_id, chat_id = _seed_chat(organizer.id, state="read_only", read_only_since=BASE)
    _seed_going(event_id, gone.id, status="left")
    (message,) = _seed_messages(chat_id, _user_message(gone.id, 1))

    body = _history(integration_client, organizer, chat_id).json()

    assert [item["message_id"] for item in body["items"]] == [str(message)]
    assert_error_response(
        _history(integration_client, gone, chat_id), status=403, error_code="CHAT_MEMBERS_ONLY"
    )


def test_errors_unknown_or_deleted_chat_non_member_and_bad_sort_key(
    integration_client: TestClient, integration_settings: Any
) -> None:
    organizer, stranger = _users(integration_client, integration_settings, 2)
    _event_id, chat_id = _seed_chat(organizer.id)
    _deleted_event, deleted_chat = _seed_chat(organizer.id, state="deleted", deleted_at=BASE)

    assert_error_response(
        _history(integration_client, organizer, uuid4()), status=404, error_code="CHAT_NOT_FOUND"
    )
    assert_error_response(
        _history(integration_client, organizer, deleted_chat),
        status=404,
        error_code="CHAT_NOT_FOUND",
    )
    assert_error_response(
        _history(integration_client, stranger, chat_id), status=403, error_code="CHAT_MEMBERS_ONLY"
    )
    assert_error_response(
        _history(integration_client, organizer, chat_id, sort_key="text"),
        status=422,
        error_code="INVALID_SORT_KEY",
    )
    unauthenticated = integration_client.get(f"/v1/chats/{chat_id}/messages")
    assert unauthenticated.status_code == 401


def test_a_cursor_without_a_time_zone_is_read_as_utc(
    integration_client: TestClient, integration_settings: Any
) -> None:
    (organizer,) = _users(integration_client, integration_settings, 1)
    _event_id, chat_id = _seed_chat(organizer.id)
    earlier, later = _seed_messages(
        chat_id, _user_message(organizer.id, 1), _user_message(organizer.id, 3)
    )

    response = _history(
        integration_client, organizer, chat_id, before_created_at="2026-12-01T12:00:02"
    )

    assert response.status_code == 200, response.text
    assert [item["message_id"] for item in response.json()["items"]] == [str(earlier)]
    assert str(later) not in response.text
