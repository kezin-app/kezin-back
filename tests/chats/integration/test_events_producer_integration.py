"""Producer-consumer: the events module's real payloads reach the chats subscribers of the
composition root, which read the event through the real `EventReader` (BRQ-09 R1; BRQ-13 A6,
A10; AD-16 T1, T5, T7).

`events.event.published` is built by the events builder from the stored event and written
through the outbox; the suspension and the revert of the organizer go through the events
owner-status reaction, which emits `events.event.unpublished` and the resume itself. A change on
the producer side breaks these tests."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.events.envelope import EventEnvelope
from app.core.dependencies import build_event_registry
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import ChatModel
from app.modules.events.domain.enums import EventState, PublishVia
from app.modules.events.domain.events import event_published_event
from app.modules.events.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyEventRepository,
)
from app.modules.users.domain.enums import StatusChangeCause, UserStatus
from tests.events.integration.test_owner_status_integration import (
    STATUS,
    _deliver,
    _run,
    _seed,
    _status_changed,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


async def _emit_published(engine: Any, event_id: UUID) -> None:
    async with AsyncSession(engine) as session:
        event = await SqlAlchemyEventRepository(session).get_event(event_id)
        assert event is not None
        await OutboxStore(session, build_event_registry()).emit(
            event_published_event(
                event,
                via=PublishVia.DIRECT,
                is_resume=False,
                published_at=datetime.now(UTC),
                review_round=event.review_round,
            )
        )
        await session.commit()


async def _deliver_latest(engine: Any, event_id: UUID, name: str, subscriber: str) -> None:
    """Hand the newest outbox row `name` of the event to a chats subscriber, as the worker does."""
    async with AsyncSession(engine) as session:
        row = await session.scalar(
            select(OutboxEventModel)
            .where(
                OutboxEventModel.name == name,
                OutboxEventModel.payload["event_id"].astext == str(event_id),
            )
            .order_by(OutboxEventModel.aggregate_seq.desc())
            .limit(1)
        )
    assert row is not None
    await _deliver(
        engine,
        subscriber,
        EventEnvelope(
            outbox_id=row.outbox_id,
            name=row.name,
            version=row.version,
            occurred_at=row.occurred_at,
            aggregate_type=row.aggregate_type,
            aggregate_id=row.aggregate_id,
            aggregate_seq=row.aggregate_seq,
            payload=dict(row.payload),
        ),
    )


async def _chat(engine: Any, event_id: UUID) -> ChatModel:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        chat = await session.scalar(select(ChatModel).where(ChatModel.event_id == event_id))
    assert chat is not None
    return chat


def test_publication_suspension_and_revert_of_the_organizer_create_freeze_and_resume_the_chat(
    integration_session_maker: SessionMaker,
) -> None:
    owner = uuid4()
    start_at = datetime.now(UTC) + timedelta(days=3)

    async def scenario(engine: Any) -> tuple[Any, ...]:
        event_id = await _seed(engine, owner, state=EventState.PUBLISHED, start_at=start_at)
        await _emit_published(engine, event_id)
        await _deliver_latest(
            engine, event_id, "events.event.published", "chats.create_on_event_published"
        )
        created = await _chat(engine, event_id)

        await _deliver(
            engine,
            STATUS,
            _status_changed(
                owner, UserStatus.SUSPENDED, UserStatus.ACTIVE, StatusChangeCause.MODERATION_APPLIED
            ),
        )
        await _deliver_latest(
            engine, event_id, "events.event.unpublished", "chats.freeze_on_event_unpublished"
        )
        frozen = await _chat(engine, event_id)

        await _deliver(
            engine,
            STATUS,
            _status_changed(
                owner,
                UserStatus.ACTIVE,
                UserStatus.SUSPENDED,
                StatusChangeCause.MODERATION_REVERTED,
            ),
        )
        await _deliver_latest(
            engine, event_id, "events.event.published", "chats.create_on_event_published"
        )
        return event_id, created, frozen, await _chat(engine, event_id)

    event_id, created, frozen, resumed = _run(integration_session_maker, scenario)

    assert (created.event_id, created.organizer_id, created.state) == (event_id, owner, "open")
    assert created.event_end_at == start_at + timedelta(hours=3)
    assert created.read_only_at == created.event_end_at + timedelta(days=7)
    assert (frozen.id, frozen.state, frozen.frozen_at is not None) == (
        created.id,
        "read_only",
        True,
    )
    assert (resumed.id, resumed.state, resumed.frozen_at) == (created.id, "open", None)
