import asyncio
import logging
from datetime import UTC, datetime
from typing import cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import EventEnvelope
from app.common.events.registry import SubscriberRegistry
from app.core.dependencies import build_event_registry, build_subscribers
from app.modules.auth.application.subscribers import (
    ERASE_DELETED_USER_SUBSCRIBER,
    erase_deleted_user_subscriber,
)
from tests.auth.fakes import InMemoryAuthRepository, auth_session

NOW = datetime(2026, 11, 25, 22, 0, tzinfo=UTC)
DB_SESSION = cast(AsyncSession, object())


def _deleted(user_id: UUID, *, payload_user_id: object = None) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name="users.user.deleted",
        version=2,
        occurred_at=NOW,
        aggregate_type="user",
        aggregate_id=user_id,
        aggregate_seq=1,
        payload={
            "user_id": str(user_id if payload_user_id is None else payload_user_id),
            "deleted_at": NOW.isoformat(),
            "held_scopes": [],
        },
    )


def test_subscriber_listens_to_user_deleted_v2_and_is_registered() -> None:
    subscriber = erase_deleted_user_subscriber(lambda session: InMemoryAuthRepository())

    assert subscriber.name == ERASE_DELETED_USER_SUBSCRIBER == "auth.erase_deleted_user"
    assert (subscriber.event_name, subscriber.event_version) == ("users.user.deleted", 2)
    registry = SubscriberRegistry.build(build_subscribers(), build_event_registry())
    # Auth, media, invitations, requests, blocks, notifications, plans and chats all react to the deletion; each effect is independent.
    assert [item.name for item in registry.for_event("users.user.deleted", 2)] == [
        ERASE_DELETED_USER_SUBSCRIBER,
        "media.erase_user_media",
        "invitations.erase_on_user_deleted",
        "requests.erase_on_user_deleted",
        "blocks.remove_user_blocks",
        "notifications.erase_on_user_deleted",
        "notifications.remove_staff_push_tokens_on_user_deleted",
        "plans.erase_items_on_user_deleted",
        "plans.erase_reminders_on_user_deleted",
        "chats.erase_on_user_deleted",
        "chats.close_sockets_on_user_deleted",
    ]
    assert registry.for_event("users.user.status_changed", 1) == ()


def test_handle_removes_the_users_rows_on_the_given_session(
    caplog: pytest.LogCaptureFixture,
) -> None:
    user_id = uuid4()
    repository = InMemoryAuthRepository(auth_session(user_id))
    repository.identities[("phone", "+77010000001")] = (user_id, None, NOW)
    sessions_used: list[object] = []

    def repository_for(session: AsyncSession) -> InMemoryAuthRepository:
        sessions_used.append(session)
        return repository

    event = _deleted(user_id)
    with caplog.at_level(logging.INFO, logger="app.modules.auth.application.subscribers"):
        asyncio.run(erase_deleted_user_subscriber(repository_for).handle(event, DB_SESSION))

    assert sessions_used == [DB_SESSION]
    assert repository.sessions == {}
    assert repository.identities == {}
    assert [record.getMessage() for record in caplog.records] == [
        f"auth_deleted_user_erased user_id={user_id} outbox_id={event.outbox_id} "
        "identities=1 sessions=1 staff_credentials=0 kept=0"
    ]
    assert "+77010000001" not in caplog.text


def test_a_malformed_payload_fails_the_delivery() -> None:
    subscriber = erase_deleted_user_subscriber(lambda session: InMemoryAuthRepository())

    with pytest.raises(ValueError):
        asyncio.run(subscriber.handle(_deleted(uuid4(), payload_user_id="not-a-uuid"), DB_SESSION))


def test_an_event_for_another_aggregate_erases_nothing() -> None:
    user_id = uuid4()
    repository = InMemoryAuthRepository(auth_session(user_id))
    subscriber = erase_deleted_user_subscriber(lambda session: repository)

    with pytest.raises(ValueError, match="aggregate_id"):
        asyncio.run(subscriber.handle(_deleted(uuid4(), payload_user_id=user_id), DB_SESSION))
    assert len(repository.sessions) == 1
