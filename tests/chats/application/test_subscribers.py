"""The chats subscribers read the `_events.md` payload fields after the outbox JSON conversion and
filter the events that do not concern the chat."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from app.common.events.envelope import EventEnvelope
from app.common.events.json_safe import to_json_safe
from app.common.events.subscriber import Subscriber
from app.modules.chats.application.subscribers import chat_lifecycle_subscribers
from app.modules.chats.domain.enums import ChatState
from tests.chats.fakes import (
    NOW,
    FakeEventReader,
    FakeOutbox,
    InMemoryChatRepository,
    make_chat,
    make_facts,
)


def _subscribers(chats: InMemoryChatRepository, events: FakeEventReader) -> dict[str, Subscriber]:
    built = chat_lifecycle_subscribers(
        lambda _s: chats,
        lambda _s: events,
        lambda _s: FakeOutbox(),
    )
    return {item.event_name: item for item in built}


def _deliver(subscriber: Subscriber, payload: dict[str, Any]) -> None:
    envelope = EventEnvelope(
        outbox_id=uuid4(),
        name=subscriber.event_name,
        version=subscriber.event_version,
        occurred_at=datetime.now(UTC),
        aggregate_type="event",
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=to_json_safe(payload, "payload"),
    )
    asyncio.run(subscriber.handle(envelope, None))  # type: ignore[arg-type]


def test_the_six_subscribers_have_stable_names() -> None:
    names = {s.name for s in _subscribers(InMemoryChatRepository(), FakeEventReader()).values()}

    assert names == {
        "chats.create_on_event_published",
        "chats.update_end_on_event_changed",
        "chats.freeze_on_event_hidden",
        "chats.freeze_on_event_unpublished",
        "chats.cancel_on_event_cancelled",
        "chats.delete_on_event_data_purged",
    }


def test_published_creates_the_chat_from_the_payload() -> None:
    chats = InMemoryChatRepository()
    event_id, organizer_id = uuid4(), uuid4()

    _deliver(
        _subscribers(chats, FakeEventReader())["events.event.published"],
        {
            "event_id": event_id,
            "organizer_id": organizer_id,
            "end_at": NOW + timedelta(days=1),
            "published_at": NOW,
            "is_resume": False,
        },
    )

    assert chats.chats[event_id].organizer_id == organizer_id


def test_changed_moves_the_end_only_when_end_at_changed() -> None:
    chat = make_chat()
    chats = InMemoryChatRepository({chat.event_id: chat})
    changed = _subscribers(chats, FakeEventReader())["events.event.changed"]
    new_end = chat.event_end_at + timedelta(hours=1)

    _deliver(
        changed,
        {"event_id": chat.event_id, "changed_fields": ["title"], "new": {"end_at": new_end}},
    )
    assert chats.chats[chat.event_id].event_end_at == chat.event_end_at

    _deliver(
        changed,
        {"event_id": chat.event_id, "changed_fields": ["end_at"], "new": {"end_at": new_end}},
    )
    assert chats.chats[chat.event_id].event_end_at == new_end


def test_unpublished_from_review_does_not_freeze_and_from_published_does() -> None:
    chat = make_chat()
    chats = InMemoryChatRepository({chat.event_id: chat})
    events = FakeEventReader({chat.event_id: make_facts(chat.event_id, state="draft")})
    unpublished = _subscribers(chats, events)["events.event.unpublished"]
    payload = {"event_id": chat.event_id, "unpublished_at": NOW}

    _deliver(unpublished, {**payload, "previous_state": "under_review"})
    assert chats.chats[chat.event_id].state == ChatState.OPEN

    _deliver(unpublished, {**payload, "previous_state": "published"})
    assert chats.chats[chat.event_id].frozen_at == NOW


def test_hidden_cancelled_and_data_purged_read_their_times() -> None:
    chat = make_chat()
    chats = InMemoryChatRepository({chat.event_id: chat})
    subscribers = _subscribers(
        chats, FakeEventReader({chat.event_id: make_facts(chat.event_id, state="hidden")})
    )

    _deliver(subscribers["events.event.hidden"], {"event_id": chat.event_id, "hidden_at": NOW})
    _deliver(
        subscribers["events.event.cancelled"], {"event_id": chat.event_id, "cancelled_at": NOW}
    )
    assert chats.chats[chat.event_id].cancelled_at == NOW

    _deliver(subscribers["events.event.data_purged"], {"event_id": chat.event_id, "purged_at": NOW})
    assert chats.chats[chat.event_id].state == ChatState.DELETED


def _moderation_subscribers(
    world_chats: InMemoryChatRepository,
    messages: Any,
    realtime: Any,
) -> dict[str, Subscriber]:
    from app.modules.chats.application.subscribers import (
        ModerationDeps,
        message_moderation_subscribers,
    )
    from tests.chats.fakes import FakeBlocks, FakeMembership

    built = message_moderation_subscribers(
        ModerationDeps(
            chats_for=lambda _s: world_chats,
            messages_for=lambda _s: messages,
            memberships_for=lambda _s: FakeMembership(),
            blocks_for=lambda _s: FakeBlocks(),
            outbox_for=lambda _s: FakeOutbox(),
            realtime_for=lambda: realtime,
        )
    )
    return {item.name: item for item in built}


def test_the_moderation_subscribers_apply_a_hide_after_the_commit_and_ignore_other_targets() -> (
    None
):
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.common.after_commit import run_after_commit
    from app.modules.chats.domain.entities import ChatMessage
    from app.modules.chats.domain.enums import MessageKind, MessageStatus
    from tests.chats.fakes import FakeRealtimeStore, InMemoryMessageModerationRepository

    chats, messages, realtime = (
        InMemoryChatRepository(),
        InMemoryMessageModerationRepository(),
        FakeRealtimeStore(),
    )
    chat = chats.add(make_chat())
    message = messages.add(
        ChatMessage(
            id=uuid4(),
            chat_id=chat.id,
            kind=MessageKind.USER,
            author_id=uuid4(),
            system_event=None,
            text="Hello",
            contains_link=False,
            client_message_id=None,
            status=MessageStatus.SENT,
            created_at=NOW,
        )
    )
    subscribers = _moderation_subscribers(chats, messages, realtime)
    assert set(subscribers) == {
        "chats.apply_message_moderation",
        "chats.revert_message_moderation",
    }
    applied = subscribers["chats.apply_message_moderation"]
    assert (applied.event_name, applied.event_version) == ("reports.moderation_action.applied", 3)
    reverted = subscribers["chats.revert_message_moderation"]
    assert (reverted.event_name, reverted.event_version) == (
        "reports.moderation_action.reverted",
        2,
    )
    session = AsyncSession()

    def deliver(subscriber: Subscriber, payload: dict[str, Any]) -> None:
        envelope = EventEnvelope(
            outbox_id=uuid4(),
            name=subscriber.event_name,
            version=subscriber.event_version,
            occurred_at=datetime.now(UTC),
            aggregate_type="moderation_action",
            aggregate_id=uuid4(),
            aggregate_seq=1,
            payload=to_json_safe(payload, "payload"),
        )
        asyncio.run(subscriber.handle(envelope, session))

    base = {"action_id": uuid4(), "target_id": message.id, "occurred_at": NOW}
    deliver(applied, {**base, "target_type": "event", "action_type": "hide_content"})
    deliver(applied, {**base, "target_type": "message", "action_type": "warn"})
    assert messages.messages[message.id].status == MessageStatus.SENT

    deliver(
        applied,
        {**base, "target_type": "message", "action_type": "hide_content", "case_id": uuid4()},
    )
    assert messages.messages[message.id].status == MessageStatus.HIDDEN_PENDING_REVIEW
    assert realtime.published == []
    asyncio.run(run_after_commit(session))
    assert {frame.frame["type"] for frame in realtime.published} == {
        "message_removed",
        "unread_changed",
    }

    deliver(
        reverted,
        {**base, "target_type": "message", "reverted_action_type": "hide_content"},
    )
    assert messages.messages[message.id].status == MessageStatus.SENT


def _reaction_subscribers(
    chats: InMemoryChatRepository, memberships: Any, realtime: Any, registry: Any
) -> dict[str, Subscriber]:
    from app.modules.chats.application.subscribers import (
        RealtimeReactionDeps,
        realtime_reaction_subscribers,
    )
    from tests.chats.fakes import FakeBlocks

    built = realtime_reaction_subscribers(
        RealtimeReactionDeps(
            chats_for=lambda _s: chats,
            memberships_for=lambda _s: memberships,
            blocks_for=lambda _s: FakeBlocks(),
            realtime_for=lambda: realtime,
            registry_for=lambda: registry,
        )
    )
    return {item.name: item for item in built}


def _deliver_and_commit(subscriber: Subscriber, payload: dict[str, Any]) -> None:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.common.after_commit import run_after_commit

    session = AsyncSession()
    envelope = EventEnvelope(
        outbox_id=uuid4(),
        name=subscriber.event_name,
        version=subscriber.event_version,
        occurred_at=datetime.now(UTC),
        aggregate_type="participation",
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=to_json_safe(payload, "payload"),
    )

    async def run() -> None:
        await subscriber.handle(envelope, session)
        await run_after_commit(session)

    asyncio.run(run())


def test_the_realtime_reactions_subscribe_to_the_contract_events() -> None:
    from tests.chats.fakes import FakeMembership, FakeRealtimeStore, FakeSocketRegistry

    subscribers = _reaction_subscribers(
        InMemoryChatRepository(), FakeMembership(), FakeRealtimeStore(), FakeSocketRegistry()
    )

    assert {name: (s.event_name, s.event_version) for name, s in subscribers.items()} == {
        "chats.revoke_membership_on_participation_ended": (
            "participations.participation.ended",
            1,
        ),
        "chats.publish_unread_on_participation_joined": ("participations.participation.joined", 1),
        "chats.close_sockets_on_status_changed": ("users.user.status_changed", 2),
        "chats.close_sockets_on_user_deleted": ("users.user.deleted", 2),
        "chats.publish_unread_on_block_created": ("blocks.block.created", 1),
        "chats.publish_unread_on_block_removed": ("blocks.block.removed", 1),
    }


def test_the_reactions_read_the_payloads_and_push_after_the_commit() -> None:
    from tests.chats.fakes import FakeMembership, FakeRealtimeStore, FakeSocketRegistry

    chats, realtime = InMemoryChatRepository(), FakeRealtimeStore()
    chat = chats.add(make_chat())
    member, leaver = uuid4(), uuid4()
    memberships = FakeMembership(going={(chat.event_id, member)})
    subscribers = _reaction_subscribers(chats, memberships, realtime, FakeSocketRegistry())

    _deliver_and_commit(
        subscribers["chats.publish_unread_on_participation_joined"],
        {"participation_id": uuid4(), "event_id": chat.event_id, "user_id": member},
    )
    _deliver_and_commit(
        subscribers["chats.revoke_membership_on_participation_ended"],
        {"participation_id": uuid4(), "event_id": chat.event_id, "user_id": leaver},
    )
    _deliver_and_commit(
        subscribers["chats.close_sockets_on_status_changed"],
        {"user_id": member, "status": "suspended", "previous_status": "active"},
    )
    _deliver_and_commit(
        subscribers["chats.close_sockets_on_status_changed"],
        {"user_id": member, "status": "banned", "previous_status": "suspended"},
    )
    _deliver_and_commit(
        subscribers["chats.close_sockets_on_user_deleted"],
        {"user_id": leaver, "deleted_at": NOW, "held_scopes": []},
    )
    _deliver_and_commit(
        subscribers["chats.publish_unread_on_block_created"],
        {"blocker_id": member, "blocked_id": leaver, "created_at": NOW},
    )

    assert [(f.user_id, f.frame["type"]) for f in realtime.published] == [
        (member, "unread_changed"),
        (leaver, "membership_revoked"),
        (member, "socket_close"),
        (leaver, "socket_close"),
    ]


def test_the_lifecycle_subscribers_push_chat_state_changed_when_built_with_frames() -> None:
    from app.modules.chats.application.subscribers import state_frames_for
    from tests.chats.fakes import FakeBlocks, FakeMembership, FakeRealtimeStore

    chats, realtime = InMemoryChatRepository(), FakeRealtimeStore()
    chat = chats.add(make_chat())
    realtime.connected.add(chat.organizer_id)
    built = chat_lifecycle_subscribers(
        lambda _s: chats,
        lambda _s: FakeEventReader(),
        lambda _s: FakeOutbox(),
        state_frames_for(
            lambda _s: chats, lambda _s: FakeMembership(), lambda _s: FakeBlocks(), lambda: realtime
        ),
    )
    hidden = {item.event_name: item for item in built}["events.event.hidden"]

    _deliver_and_commit(hidden, {"event_id": chat.event_id, "hidden_at": NOW})

    assert [(f.user_id, f.frame["type"]) for f in realtime.published] == [
        (chat.organizer_id, "chat_state_changed"),
        (chat.organizer_id, "unread_changed"),
    ]
