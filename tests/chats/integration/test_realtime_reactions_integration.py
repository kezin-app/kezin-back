"""The realtime reactions of story 19-9 end to end: a real producer writes the event (the users
status writer, the blocks API, the participations and users payload builders), the real worker
delivers it to the subscribers `build_subscribers()` binds, they publish on Redis through the
worker's client, and the app's hub hands the frame to a real socket of the TestClient
(BRQ-09 A2, AC4, AC12; BRQ-11 R6; AD-13; rubric F20).

Frames are received with a timeout, never a sleep.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from redis import Redis as SyncRedis
from redis.asyncio import Redis
from sqlalchemy import update

from app.common.authorization.redis_store import RedisAccessStateStore
from app.core.database import SqlAlchemyUnitOfWork, create_engine, create_session_maker
from app.core.dependencies import build_event_registry, build_subscribers
from app.core.outbox.store import OutboxStore
from app.modules.chats.application.subscribers import (
    CLOSE_SOCKETS_ON_STATUS_CHANGED_SUBSCRIBER,
    CLOSE_SOCKETS_ON_USER_DELETED_SUBSCRIBER,
    REVOKE_ON_PARTICIPATION_ENDED_SUBSCRIBER,
    UNREAD_ON_BLOCK_CREATED_SUBSCRIBER,
    UNREAD_ON_BLOCK_REMOVED_SUBSCRIBER,
    UNREAD_ON_PARTICIPATION_JOINED_SUBSCRIBER,
    UPDATE_END_ON_CHANGED_SUBSCRIBER,
)
from app.modules.participations.domain.entities import Participation
from app.modules.participations.domain.enums import EndReason, JoinPath, ParticipationStatus
from app.modules.participations.domain.events import (
    participation_ended_event,
    participation_joined_event,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationModel,
)
from app.modules.users.application.operations.apply_account_hold_operation import (
    apply_account_hold,
)
from app.modules.users.domain.entities import NewAccountHold
from app.modules.users.domain.enums import AccountHoldKind, AccountHoldSource, StatusChangeCause
from app.modules.users.domain.events import user_deleted_event
from app.modules.users.infrastructure.persistence.sqlalchemy_account_hold_repository import (
    SqlAlchemyAccountHoldRepository,
)
from tests.chats.socket_support import (
    BASE,
    close_code,
    connect,
    ready,
    receive_until,
    seed_going,
    subscribe,
)
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

SUBSCRIBERS = {
    REVOKE_ON_PARTICIPATION_ENDED_SUBSCRIBER,
    UNREAD_ON_PARTICIPATION_JOINED_SUBSCRIBER,
    CLOSE_SOCKETS_ON_STATUS_CHANGED_SUBSCRIBER,
    CLOSE_SOCKETS_ON_USER_DELETED_SUBSCRIBER,
    UNREAD_ON_BLOCK_CREATED_SUBSCRIBER,
    UNREAD_ON_BLOCK_REMOVED_SUBSCRIBER,
    UPDATE_END_ON_CHANGED_SUBSCRIBER,
}
World = tuple[AuthenticatedUser, AuthenticatedUser, UUID, UUID]


def _deliver_pending(settings: Any) -> None:
    """The real worker delivers every pending outbox row to the bound subscribers above."""
    subscribers = [s for s in build_subscribers() if s.name in SUBSCRIBERS]
    assert {s.name for s in subscribers} == SUBSCRIBERS

    async def scenario() -> None:
        async with OutboxHarness(
            settings, events=build_event_registry(), subscribers=subscribers, jobs=()
        ) as harness:
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())


def _emit(event: Any) -> None:
    async def operation(session: Any) -> None:
        await OutboxStore(session, build_event_registry()).emit(event)
        await session.commit()

    run_db_operation(operation)


def _participation(participation_id: UUID, event_id: UUID, user_id: UUID) -> Participation:
    return Participation(
        id=participation_id,
        event_id=event_id,
        user_id=user_id,
        status=ParticipationStatus.GOING,
        join_path=JoinPath.OPEN,
        via_reliability_restriction=False,
        requested_at=None,
        decision=None,
        decided_by=None,
        decided_at=None,
        expiry_reason=None,
        joined_at=BASE,
        left_at=None,
        end_reason=None,
        late_withdrawal=False,
        created_at=BASE,
    )


def _leave(participation_id: UUID) -> None:
    async def operation(session: Any) -> None:
        await session.execute(
            update(ParticipationModel)
            .where(ParticipationModel.id == participation_id)
            .values(status="left", left_at=BASE, end_reason="self")
        )
        await session.commit()

    run_db_operation(operation)


def _send(client: TestClient, author: AuthenticatedUser, chat_id: UUID, text: str) -> None:
    sent = client.post(
        f"/v1/chats/{chat_id}/messages",
        json={"text": text},
        headers={**auth_headers(author.access_token), "Idempotency-Key": str(uuid4())},
    )
    assert sent.status_code == 201, sent.text


class _NoRevocation:
    async def revoke_all_sessions(self, *args: Any) -> int:
        raise AssertionError("a suspension revokes nothing")


def _suspend(settings: Any, user_id: UUID) -> None:
    """A suspension through the single users status writer, the real producer of
    `users.user.status_changed` (AD-10), committed through the unit of work."""

    async def command() -> None:
        engine = create_engine(
            settings.database_url_async, connect_timeout=settings.database_connect_timeout
        )
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        now = datetime.now(UTC)
        try:
            async with create_session_maker(engine)() as session:
                await apply_account_hold(
                    SqlAlchemyAccountHoldRepository(session),
                    OutboxStore(session, build_event_registry()),
                    cast(Any, _NoRevocation()),
                    RedisAccessStateStore(redis, ttl_seconds=60),
                    session,
                    user_id=user_id,
                    add=NewAccountHold(
                        kind=AccountHoldKind.SUSPENSION,
                        source=AccountHoldSource.REPORTS_ACTION,
                        source_ref=uuid4(),
                        starts_at=now,
                        ends_at=now + timedelta(days=3),
                    ),
                    cause=StatusChangeCause.MODERATION_APPLIED,
                    now=now,
                )
                await SqlAlchemyUnitOfWork(session).commit()
        finally:
            await redis.aclose()
            await engine.dispose()

    asyncio.run(command())


def test_a_suspension_by_the_users_status_writer_closes_the_users_sockets_with_4403(
    integration_client: TestClient,
    integration_settings: Any,
    receiver: ThreadPoolExecutor,
    chat_world: World,
) -> None:
    organizer, member, _, _ = chat_world

    with (
        connect(integration_client, member) as socket,
        connect(integration_client, organizer) as bystander,
    ):
        ready(receiver, socket, member.id)
        ready(receiver, bystander, organizer.id)

        _suspend(integration_settings, member.id)
        _deliver_pending(integration_settings)

        assert close_code(receiver, socket) == 4403
        bystander.send_json({"type": "ping"})
        assert receive_until(receiver, bystander, "pong")[-1]["type"] == "pong"


def test_a_deleted_account_loses_its_sockets(
    integration_client: TestClient,
    integration_settings: Any,
    receiver: ThreadPoolExecutor,
    chat_world: World,
) -> None:
    _, member, _, _ = chat_world

    with connect(integration_client, member) as socket:
        ready(receiver, socket, member.id)

        _emit(user_deleted_event(user_id=member.id, deleted_at=datetime.now(UTC), held_scopes=[]))
        _deliver_pending(integration_settings)

        assert close_code(receiver, socket) == 4403


def test_a_left_participant_gets_membership_revoked_and_leaves_the_presence(
    integration_client: TestClient,
    integration_settings: Any,
    receiver: ThreadPoolExecutor,
    sync_redis: SyncRedis,
) -> None:
    organizer = create_authenticated_user(integration_client, integration_settings)
    leaver = create_authenticated_user(integration_client, integration_settings)
    from tests.chats.socket_support import seed_chat

    event_id, chat_id = seed_chat(organizer.id)
    participation_id = seed_going(event_id, leaver.id)

    with connect(integration_client, leaver) as socket:
        ready(receiver, socket, leaver.id)
        assert subscribe(receiver, socket, chat_id)["type"] == "subscribed"
        assert sync_redis.zcard(f"chats:presence:{chat_id}") == 1

        _leave(participation_id)
        _emit(
            participation_ended_event(
                replace(
                    _participation(participation_id, event_id, leaver.id),
                    status=ParticipationStatus.LEFT,
                    left_at=BASE,
                    end_reason=EndReason.SELF,
                ),
                was_confirmed=False,
                after_organizer_change=False,
                ended_at=BASE,
            )
        )
        _deliver_pending(integration_settings)

        revoked = receive_until(receiver, socket, "membership_revoked")[-1]
        assert revoked == {"type": "membership_revoked", "chat_id": str(chat_id)}
        assert sync_redis.zcard(f"chats:presence:{chat_id}") == 0


def test_a_new_member_gets_the_unread_count_of_the_chat(
    integration_client: TestClient,
    integration_settings: Any,
    receiver: ThreadPoolExecutor,
    chat_world: World,
) -> None:
    organizer, _, event_id, chat_id = chat_world
    newcomer = create_authenticated_user(integration_client, integration_settings)
    _send(integration_client, organizer, chat_id, "welcome")
    _send(integration_client, organizer, chat_id, "see you there")
    participation_id = seed_going(event_id, newcomer.id)

    with connect(integration_client, newcomer) as socket:
        ready(receiver, socket, newcomer.id)

        _emit(
            participation_joined_event(
                _participation(participation_id, event_id, newcomer.id),
                joined_at=BASE,
                event_start_at=BASE + timedelta(days=1),
            )
        )
        _deliver_pending(integration_settings)

        unread = receive_until(receiver, socket, "unread_changed")[-1]
        assert unread == {
            "type": "unread_changed",
            "chat_id": str(chat_id),
            "event_id": str(event_id),
            "unread_count": 2,
        }


def test_a_block_and_an_unblock_send_the_blockers_new_count(
    integration_client: TestClient,
    integration_settings: Any,
    receiver: ThreadPoolExecutor,
    chat_world: World,
) -> None:
    organizer, member, event_id, chat_id = chat_world
    talker = create_authenticated_user(integration_client, integration_settings)
    seed_going(event_id, talker.id)

    def unread_of_chat(socket: Any) -> int:
        while True:
            frame = receive_until(receiver, socket, "unread_changed")[-1]
            if frame["chat_id"] == str(chat_id):
                return int(frame["unread_count"])

    with connect(integration_client, member) as socket:
        ready(receiver, socket, member.id)
        _send(integration_client, talker, chat_id, "first")
        _send(integration_client, talker, chat_id, "second")
        _send(integration_client, organizer, chat_id, "third")
        while unread_of_chat(socket) != 3:
            pass

        blocked = integration_client.post(
            "/v1/blocks",
            json={"user_id": str(talker.id)},
            headers=auth_headers(member.access_token),
        )
        assert blocked.status_code == 201, blocked.text
        _deliver_pending(integration_settings)
        assert unread_of_chat(socket) == 1

        unblocked = integration_client.delete(
            f"/v1/blocks/{talker.id}", headers=auth_headers(member.access_token)
        )
        assert unblocked.status_code == 204, unblocked.text
        _deliver_pending(integration_settings)
        assert unread_of_chat(socket) == 3


def test_a_moved_end_reaches_a_subscribed_member_as_chat_state_changed(
    integration_client: TestClient,
    integration_settings: Any,
    receiver: ThreadPoolExecutor,
    chat_world: World,
) -> None:
    from app.common.events.envelope import DomainEvent

    organizer, member, event_id, chat_id = chat_world
    new_end = datetime.now(UTC).replace(microsecond=0) + timedelta(days=2)

    with connect(integration_client, member) as socket:
        ready(receiver, socket, member.id)
        subscribe(receiver, socket, chat_id)

        _emit(
            DomainEvent(
                name="events.event.changed",
                version=2,
                aggregate_id=event_id,
                payload={
                    "event_id": event_id,
                    "organizer_id": organizer.id,
                    "changed_fields": ["end_at"],
                    "new": {"end_at": new_end},
                    "changed_at": datetime.now(UTC),
                },
            )
        )
        _deliver_pending(integration_settings)

        frame = receive_until(receiver, socket, "chat_state_changed")[-1]
        assert frame["chat_id"] == str(chat_id)
        assert frame["state"] == "open"
        assert frame["read_only_at"].endswith("Z")
        assert datetime.fromisoformat(frame["read_only_at"]) == new_end + timedelta(days=7)
