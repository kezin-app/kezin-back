"""Moderation of chat messages and the chats ports of reports over PostgreSQL and Redis (story
19-10; BRQ-09 S2, A11, AC10; BRQ-13 A10; Decisions D-CHT-35 to D-CHT-39).

The producer is the real reports one: a message is reported through `POST /v1/reports` (which
reads the bound chats `ModerationTargetReader`), and the moderation actions are written by
reports' `create_moderation_action` on its own tables. The real worker delivers them to the
subscribers `build_subscribers()` binds, which publish through the worker's Redis client."""

import asyncio
import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from redis import Redis as SyncRedis
from sqlalchemy import select

from app.core.dependencies import build_event_registry, build_subscribers
from app.core.outbox.models import OutboxEventModel
from app.modules.chats.domain.entities import MessageModeration
from app.modules.chats.domain.enums import MessageStatus
from app.modules.chats.infrastructure.persistence.sqlalchemy_chat_message_repository import (
    SqlAlchemyChatMessageRepository,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_message_moderation_repository import (
    SqlAlchemyMessageModerationRepository,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import (
    ChatMessageModel,
    ChatModel,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationModel,
)
from app.modules.reports.application.operations.create_moderation_action_operation import (
    CreateActionCommand,
)
from app.modules.reports.domain.enums import ActionType, ActorKind, Severity, TargetType
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ReportCaseModel,
    ReportTargetSnapshotModel,
)
from tests.contract_bodies import assert_matches_contract_schema
from tests.factories.events import seed_event
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)
from tests.outbox_harness import OutboxHarness
from tests.reports.integration.reports_support import create_action

pytestmark = pytest.mark.integration

BASE = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
SUBSCRIBERS = frozenset({"chats.apply_message_moderation", "chats.revert_message_moderation"})


def _seed_chat(organizer_id: UUID) -> tuple[UUID, UUID]:
    async def operation(session: Any) -> tuple[UUID, UUID]:
        event = await seed_event(session, organizer_id=organizer_id, title="Board games night")
        chat = ChatModel(
            event_id=event.id,
            organizer_id=organizer_id,
            event_end_at=event.end_at,
            read_only_at=event.end_at + timedelta(days=7),
        )
        session.add(chat)
        await session.commit()
        return event.id, chat.id

    return run_db_operation(operation)


def _seed_going(event_id: UUID, user_id: UUID) -> None:
    async def operation(session: Any) -> None:
        session.add(
            ParticipationModel(
                event_id=event_id,
                user_id=user_id,
                status="going",
                join_path="open",
                joined_at=BASE,
                created_at=BASE,
            )
        )
        await session.commit()

    run_db_operation(operation)


def _seed_messages(chat_id: UUID, rows: list[dict[str, Any]]) -> list[UUID]:
    """One message per row, a minute apart; a row without `kind` is a user message."""

    async def operation(session: Any) -> list[UUID]:
        ids: list[UUID] = []
        for index, row in enumerate(rows):
            values: dict[str, Any] = {"kind": "user", "text": f"message {index}", **row}
            if values["kind"] == "system":
                values.update(author_id=None, text=None, system_event="event_cancelled")
            model = ChatMessageModel(
                id=uuid4(),
                chat_id=chat_id,
                created_at=BASE + timedelta(minutes=index),
                **values,
            )
            session.add(model)
            ids.append(model.id)
        await session.commit()
        return ids

    return run_db_operation(operation)


def _message(message_id: UUID) -> ChatMessageModel:
    async def operation(session: Any) -> ChatMessageModel:
        model = await session.get(ChatMessageModel, message_id)
        assert model is not None
        return model

    return run_db_operation(operation)


def _removed_events() -> list[OutboxEventModel]:
    async def operation(session: Any) -> list[OutboxEventModel]:
        rows = await session.scalars(
            select(OutboxEventModel)
            .where(OutboxEventModel.name == "chats.message.removed")
            .order_by(OutboxEventModel.occurred_at)
        )
        return list(rows)

    return run_db_operation(operation)


def _frames(pubsub: Any) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        message = pubsub.get_message(timeout=0.2)
        if message is None:
            if frames:
                break
            continue
        frames.append(json.loads(message["data"]))
    return frames


def _deliver_pending(settings: Any) -> None:
    subscribers = [s for s in build_subscribers() if s.name in SUBSCRIBERS]
    assert {s.name for s in subscribers} == SUBSCRIBERS

    async def scenario() -> None:
        async with OutboxHarness(
            settings, events=build_event_registry(), subscribers=subscribers, jobs=()
        ) as harness:
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())


def _report(client: TestClient, reporter: AuthenticatedUser, message_id: UUID) -> Any:
    return client.post(
        "/v1/reports",
        json={
            "target_type": "message",
            "target_id": str(message_id),
            "category": "r6",
            "description": "This message insults the other members of the chat.",
            "evidence_media_ids": [],
            "happened_offline": False,
            "offline_date": None,
            "contact_allowed": True,
            "is_depicted_person": False,
        },
        headers={
            **auth_headers(reporter.access_token),
            "Accept-Language": "en",
            "Idempotency-Key": str(uuid4()),
        },
    )


def _case_of(reporter_id: UUID) -> tuple[ReportCaseModel, ReportTargetSnapshotModel]:
    async def operation(session: Any) -> tuple[ReportCaseModel, ReportTargetSnapshotModel]:
        case = (
            await session.execute(
                select(ReportCaseModel).where(ReportCaseModel.reporter_user_id == reporter_id)
            )
        ).scalar_one()
        snapshot = await session.get(ReportTargetSnapshotModel, case.snapshot_id)
        return case, snapshot

    return run_db_operation(operation)


def _action(action_type: ActionType, message_id: UUID, author_id: UUID, case_id: UUID) -> UUID:
    return create_action(
        CreateActionCommand(
            action_type=action_type,
            actor_kind=ActorKind.STAFF,
            actor_staff_id=uuid4(),
            target_type=TargetType.MESSAGE,
            target_id=message_id,
            subject_user_id=author_id,
            case_id=case_id,
            rule_code="P3",
            reason="Insults towards members.",
            severity=Severity.S3,
            is_interim=action_type is ActionType.HIDE_CONTENT,
        )
    )


@pytest.fixture
def sync_redis(integration_settings: Any) -> Iterator[SyncRedis]:
    redis = SyncRedis.from_url(integration_settings.redis_url)
    try:
        yield redis
    finally:
        redis.close()


def test_a_reported_message_is_hidden_removed_and_restored_end_to_end(
    integration_client: TestClient, integration_settings: Any, sync_redis: SyncRedis
) -> None:
    organizer = create_authenticated_user(integration_client, integration_settings)
    member = create_authenticated_user(integration_client, integration_settings)
    outsider = create_authenticated_user(integration_client, integration_settings)
    event_id, chat_id = _seed_chat(organizer.id)
    _seed_going(event_id, member.id)
    before, reported, after = _seed_messages(
        chat_id,
        [
            {"author_id": member.id},
            {"author_id": organizer.id, "text": "the reported words"},
            {"author_id": member.id},
        ],
    )

    assert _report(integration_client, outsider, reported).status_code == 404
    assert _report(integration_client, organizer, reported).status_code == 403
    response = _report(integration_client, member, reported)
    assert response.status_code == 201
    case, snapshot = _case_of(member.id)
    assert (snapshot.target_type, snapshot.target_id) == ("message", reported)
    assert snapshot.owner_user_id == organizer.id and case.target_owner_user_id == organizer.id
    assert snapshot.payload["chat_id"] == str(chat_id)
    assert snapshot.payload["message"]["text"] == "the reported words"
    assert [item["message_id"] for item in snapshot.payload["surrounding"]] == [
        str(before),
        str(after),
    ]

    member_channel = sync_redis.pubsub(ignore_subscribe_messages=True)
    member_channel.subscribe(f"chats:user:{member.id}")
    author_channel = sync_redis.pubsub(ignore_subscribe_messages=True)
    author_channel.subscribe(f"chats:user:{organizer.id}")
    assert member_channel.get_message(timeout=1.0) is None
    assert author_channel.get_message(timeout=1.0) is None

    _action(ActionType.HIDE_CONTENT, reported, organizer.id, case.id)
    _deliver_pending(integration_settings)

    hidden = _message(reported)
    assert hidden.status == "hidden_pending_review" and hidden.moderation_case_id == case.id
    assert hidden.hidden_at is not None and hidden.text == "the reported words"
    removed_frame = {
        "type": "message_removed",
        "chat_id": str(chat_id),
        "message_id": str(reported),
        "visibility": "hidden",
    }
    member_frames = _frames(member_channel)
    assert removed_frame in member_frames
    for frame in member_frames:
        schema = (
            "ChatSocketMessageRemovedFrame"
            if frame["type"] == "message_removed"
            else "ChatSocketUnreadChangedFrame"
        )
        assert_matches_contract_schema(frame, schema)
    unread = [frame for frame in member_frames if frame["type"] == "unread_changed"]
    assert unread == [
        {
            "type": "unread_changed",
            "chat_id": str(chat_id),
            "event_id": str(event_id),
            "unread_count": 0,
        }
    ]
    assert _frames(author_channel) == [removed_frame]

    _action(ActionType.REMOVE_CONTENT, reported, organizer.id, case.id)
    _deliver_pending(integration_settings)

    removed = _message(reported)
    assert removed.status == "removed_by_moderator" and removed.removed_at is not None
    assert removed.hidden_at == hidden.hidden_at and removed.removed_by_staff_id is None
    assert removed.text == "the reported words"
    assert _frames(member_channel) == [{**removed_frame, "visibility": "removed_by_moderator"}]
    events = _removed_events()
    assert [event.payload["visibility"] for event in events] == [
        "hidden",
        "removed_by_moderator",
    ]
    assert events[0].aggregate_id == reported
    assert events[0].payload == {
        "message_id": str(reported),
        "chat_id": str(chat_id),
        "event_id": str(event_id),
        "author_id": str(organizer.id),
        "case_id": str(case.id),
        "visibility": "hidden",
        "at": events[0].payload["at"],
    }

    async def served(session: Any) -> Any:
        return await SqlAlchemyChatMessageRepository(session).get_visible_message(
            chat_id, reported, excluded_author_ids=frozenset()
        )

    assert run_db_operation(served).text is None

    async def removal_id(session: Any) -> UUID:
        from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
            ModerationActionModel,
        )

        return (
            await session.execute(
                select(ModerationActionModel.id).where(
                    ModerationActionModel.target_id == reported,
                    ModerationActionModel.action_type == "remove_content",
                )
            )
        ).scalar_one()

    create_action(
        CreateActionCommand(
            action_type=ActionType.RESTORE,
            actor_kind=ActorKind.STAFF,
            actor_staff_id=uuid4(),
            case_id=case.id,
            reverts_action_id=run_db_operation(removal_id),
        )
    )
    _deliver_pending(integration_settings)

    restored = _message(reported)
    assert restored.status == "sent" and restored.text == "the reported words"
    assert (restored.hidden_at, restored.removed_at, restored.moderation_case_id) == (
        None,
        None,
        None,
    )
    assert len(_removed_events()) == 2
    assert [frame["type"] for frame in _frames(member_channel)] == ["unread_changed"]
    member_channel.close()
    author_channel.close()


def test_the_moderation_repository_reads_writes_and_pages_the_thread(
    integration_settings: Any,
) -> None:
    organizer = uuid4()
    _event_id, chat_id = _seed_chat(organizer)
    _other_event, other_chat = _seed_chat(organizer)
    ids = _seed_messages(
        chat_id,
        [
            {"author_id": organizer},
            {"kind": "system"},
            {"author_id": organizer, "status": "hidden_pending_review"},
            {"author_id": organizer, "status": "removed_by_moderator"},
            {"author_id": organizer},
            {"author_id": organizer},
        ],
    )
    (foreign,) = _seed_messages(other_chat, [{"author_id": organizer}])
    case_id = uuid4()

    async def scenario(session: Any) -> None:
        repository = SqlAlchemyMessageModerationRepository(session)
        around = await repository.get_message(ids[3], for_update=True)
        assert around is not None and around.text is None
        assert around.status == MessageStatus.REMOVED_BY_MODERATOR
        assert await repository.get_message(uuid4()) is None

        thread = await repository.list_thread(chat_id, around, before=2, after=10)
        assert [message.id for message in thread] == [ids[1], ids[2], ids[4], ids[5]]
        assert thread[1].text == "message 2"
        assert foreign not in {message.id for message in thread}
        assert await repository.list_thread(chat_id, around, before=0, after=0) == []
        first = await repository.get_message(ids[0])
        assert first is not None
        assert [m.id for m in await repository.list_thread(chat_id, first, before=5, after=1)] == [
            ids[1]
        ]

        moderation = MessageModeration(
            status=MessageStatus.HIDDEN_PENDING_REVIEW,
            hidden_at=BASE,
            moderation_case_id=case_id,
            removed_at=None,
            removed_by_staff_id=None,
        )
        await repository.write_moderation(ids[0], moderation)
        await session.commit()
        assert await repository.get_moderation(ids[0]) == moderation
        assert await repository.get_moderation(uuid4()) is None

    run_db_operation(scenario)
    assert _message(ids[0]).text == "message 0"


def test_the_bound_chat_message_reader_snapshots_ten_before_and_ten_after(
    integration_settings: Any,
) -> None:
    from app.core.dependencies import get_chat_message_reader
    from app.modules.chats.domain.exceptions import ChatMessageNotFoundError

    organizer = uuid4()
    _event_id, chat_id = _seed_chat(organizer)
    ids = _seed_messages(chat_id, [{"author_id": organizer} for _ in range(25)])

    async def scenario(session: Any) -> None:
        reader = get_chat_message_reader(session)
        snapshot = await reader.snapshot_thread(chat_id, ids[12], 20)
        assert snapshot.target.message_id == ids[12]
        assert [item.message_id for item in snapshot.surrounding] == ids[2:12] + ids[13:23]
        with pytest.raises(ChatMessageNotFoundError):
            await reader.snapshot_thread(uuid4(), ids[12], 20)

    run_db_operation(scenario)


def test_the_bound_target_reader_gives_staff_a_hidden_message_and_other_users_nothing(
    integration_client: TestClient, integration_settings: Any
) -> None:
    from app.core.dependencies import get_message_moderation_target_reader
    from app.modules.users.domain.enums import UserRole, UserStatus
    from tests.integration_helpers import set_user_role_and_status

    organizer = create_authenticated_user(integration_client, integration_settings)
    moderator = create_authenticated_user(integration_client, integration_settings)
    stranger = create_authenticated_user(integration_client, integration_settings)
    set_user_role_and_status(
        integration_client, moderator.id, role=UserRole.MODERATOR, status=UserStatus.ACTIVE
    )
    _event_id, chat_id = _seed_chat(organizer.id)
    (hidden,) = _seed_messages(
        chat_id,
        [{"author_id": organizer.id, "status": "hidden_pending_review", "text": "under review"}],
    )

    async def scenario(session: Any) -> None:
        reader = get_message_moderation_target_reader(session)
        snapshot = await reader.snapshot("message", hidden, moderator.id)
        assert snapshot is not None and snapshot.owner_user_id == organizer.id
        assert snapshot.payload["message"]["text"] == "under review"
        assert await reader.snapshot("message", hidden, stranger.id) is None
        assert await reader.snapshot("message", hidden, organizer.id) is None

    run_db_operation(scenario)
