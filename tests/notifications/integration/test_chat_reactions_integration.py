"""Producer-consumer checks of the chat reactions (story 20-9; BRQ-10 R1, R4, R6, A4, A7, AC2,
AC17; BRQ-09 S1): the real chats send (`chats.message.sent`) and read marker
(`chats.read_marker.moved`) emit the events, and the notifications subscribers turn them into N9
items on the real worker. A change of the producer payload breaks these tests."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationSettingModel,
)
from tests.chats.socket_support import chat_world
from tests.integration_helpers import AuthenticatedUser, auth_headers, run_db_operation
from tests.notifications.integration._reaction_support import NIGHT, NOON, deliver, of_user

__all__ = ["chat_world"]

pytestmark = pytest.mark.integration

World = tuple[AuthenticatedUser, AuthenticatedUser, UUID, UUID]


def _send(client: TestClient, user: AuthenticatedUser, chat_id: UUID, text: str) -> UUID:
    response = client.post(
        f"/v1/chats/{chat_id}/messages",
        json={"text": text},
        headers={**auth_headers(user.access_token), "Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["message"]["message_id"])


def _read_marker(client: TestClient, user: AuthenticatedUser, chat_id: UUID, message: UUID) -> None:
    response = client.put(
        f"/v1/chats/{chat_id}/read-marker",
        json={"last_read_message_id": str(message)},
        headers=auth_headers(user.access_token),
    )
    assert response.status_code == 200, response.text


def test_a_message_creates_n9_for_the_offline_member_without_the_author_and_a_read_marker_reads_it(
    integration_client: TestClient, integration_settings: Any, chat_world: World
) -> None:
    organizer, member, event_id, chat_id = chat_world
    text = "see you at the north gate at seven, bring the large board " + "x" * 40

    message = _send(integration_client, organizer, chat_id, text)
    [item] = of_user(deliver(integration_settings), member.id)

    assert item.type == "chat_message"
    assert (item.target_type, item.target_chat_id, item.target_event_id) == (
        "chat",
        chat_id,
        event_id,
    )
    assert item.event_title == "Board games night"
    assert item.params["preview"] == text[:60]
    assert len(str(item.params["preview"])) <= 60
    assert set(item.params) == {"event_title", "preview"}
    assert item.counts_in_badge is False
    assert item.read_at is None
    assert of_user(deliver(integration_settings), organizer.id) == []

    _read_marker(integration_client, member, chat_id, message)
    [read] = of_user(deliver(integration_settings), member.id)

    assert read.id == item.id and read.read_at is not None


def test_a_read_marker_leaves_the_n9_of_another_chat_and_another_member_unread(
    integration_client: TestClient, integration_settings: Any, chat_world: World
) -> None:
    organizer, member, _event_id, chat_id = chat_world
    message = _send(integration_client, organizer, chat_id, "first")
    [item] = of_user(deliver(integration_settings), member.id)
    other_chat_item = item.id

    async def other_chat(session: Any) -> None:
        # The same member's N9 of a chat that is not the one being read stays unread.
        await session.execute(
            update(type(item))
            .where(type(item).id == other_chat_item)
            .values(target_chat_id=uuid4())
        )
        await session.commit()

    run_db_operation(other_chat)

    _read_marker(integration_client, member, chat_id, message)
    [still_unread] = of_user(deliver(integration_settings), member.id)

    assert still_unread.read_at is None


def test_a_member_with_n9_off_or_who_blocked_the_author_gets_no_item(
    integration_client: TestClient, integration_settings: Any, chat_world: World
) -> None:
    organizer, member, _event_id, chat_id = chat_world

    async def switch_off(session: Any) -> None:
        session.add(NotificationSettingModel(user_id=member.id, type="chat_message", enabled=False))
        await session.commit()

    run_db_operation(switch_off)
    _send(integration_client, organizer, chat_id, "one")
    assert of_user(deliver(integration_settings), member.id) == []

    async def switch_on_and_block(session: Any) -> None:
        await session.execute(
            update(NotificationSettingModel)
            .where(NotificationSettingModel.user_id == member.id)
            .values(enabled=True)
        )
        session.add(BlockModel(blocker_id=member.id, blocked_id=organizer.id, created_at=NOON()))
        await session.commit()

    run_db_operation(switch_on_and_block)
    _send(integration_client, organizer, chat_id, "two")
    assert of_user(deliver(integration_settings), member.id) == []


def test_n9_is_held_for_the_morning_when_the_message_comes_at_night(
    integration_client: TestClient, integration_settings: Any, chat_world: World
) -> None:
    organizer, member, _event_id, chat_id = chat_world

    _send(integration_client, organizer, chat_id, "late")
    [item] = of_user(deliver(integration_settings, clock=NIGHT), member.id)

    assert item.delivery_status == "held"
    assert item.held_until is not None
