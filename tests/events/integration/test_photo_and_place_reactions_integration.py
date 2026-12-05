"""The media and places events events consumes (BRQ-04 A17, A19, A20, R7, AC15-AC18;
adversary F11).

The media payloads come from the media event builders through the outbox JSON conversion, so a
change on the producer side breaks these tests. places does not emit `places.place.updated` yet:
its payload follows `_events.md` and the key set is asserted."""

import asyncio
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.common.events.envelope import EventEnvelope
from app.common.events.json_safe import to_json_safe
from app.core.dependencies import build_subscribers
from app.core.outbox.models import OutboxEventModel
from app.modules.events.domain.enums import EventState
from app.modules.events.infrastructure.persistence.sqlalchemy_models import EventPhotoModel
from app.modules.media.domain.enums import ImagePurpose, RejectionReason
from app.modules.media.domain.events import media_hidden_event, media_rejected_event
from tests.factories.events import make_photo, seed_event
from tests.factories.places import make_exception, seed_place

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
ALMATY = ZoneInfo("Asia/Almaty")
PLACE_UPDATED_KEYS = {"place_id", "changed_fields", "hours_changed", "updated_at"}


def _run(maker: SessionMaker, scenario: Callable[[Any], Coroutine[Any, Any, Any]]) -> Any:
    async def runner() -> Any:
        engine = create_async_engine(maker.kw["bind"].url, poolclass=NullPool)
        try:
            return await scenario(engine)
        finally:
            await engine.dispose()

    return asyncio.run(runner())


def _envelope(name: str, version: int, payload: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name=name,
        version=version,
        occurred_at=datetime.now(UTC),
        aggregate_type="media",
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=to_json_safe(payload, "payload"),
    )


def _place_updated(place_id: UUID, *, hours_changed: bool = True) -> EventEnvelope:
    return _envelope(
        "places.place.updated",
        1,
        {
            "place_id": place_id,
            "changed_fields": ["opening_hours"] if hours_changed else ["name"],
            "hours_changed": hours_changed,
            "updated_at": datetime.now(UTC),
        },
    )


async def _deliver(engine: Any, name: str, envelope: EventEnvelope) -> None:
    subscriber = {item.name: item for item in build_subscribers()}[name]
    async with AsyncSession(engine) as session:
        await subscriber.handle(envelope, session)
        await session.commit()


async def _outbox(engine: Any, event_id: UUID) -> list[tuple[str, dict[str, Any]]]:
    async with AsyncSession(engine) as session:
        rows = await session.execute(
            select(OutboxEventModel)
            .where(OutboxEventModel.payload["event_id"].astext == str(event_id))
            .order_by(OutboxEventModel.aggregate_seq)
        )
        return [(row.name, dict(row.payload)) for row in rows.scalars()]


def test_a_rejected_photo_loses_its_row_and_a_hidden_one_keeps_it(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario(engine: Any) -> Any:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            event = await seed_event(session, state=EventState.PUBLISHED)
            rejected, hidden = make_photo(event.id, 0), make_photo(event.id, 1)
            session.add_all([rejected, hidden])
            await session.commit()
        owner = event.organizer_id
        for builder in (
            media_rejected_event(
                rejected.media_id, owner, ImagePurpose.EVENT_PHOTO, RejectionReason.UNREADABLE
            ),
            media_hidden_event(
                hidden.media_id, owner, ImagePurpose.EVENT_PHOTO, uuid4(), datetime.now(UTC)
            ),
            media_rejected_event(uuid4(), owner, ImagePurpose.AVATAR, RejectionReason.UNREADABLE),
        ):
            subscriber = (
                "events.apply_media_rejected"
                if builder.name == "media.media.rejected"
                else "events.apply_media_hidden"
            )
            await _deliver(
                engine, subscriber, _envelope(builder.name, builder.version, dict(builder.payload))
            )
        async with AsyncSession(engine) as session:
            left = (
                await session.execute(
                    select(EventPhotoModel.media_id).where(EventPhotoModel.event_id == event.id)
                )
            ).scalars()
            remaining = set(left)
        return rejected.media_id, hidden.media_id, remaining, await _outbox(engine, event.id)

    rejected_id, hidden_id, remaining, outbox = _run(integration_session_maker, scenario)

    assert remaining == {hidden_id}
    assert [(name, payload["media_id"], payload["reason_code"]) for name, payload in outbox] == [
        ("events.event.photo_removed", str(rejected_id), RejectionReason.UNREADABLE.value),
        ("events.event.photo_removed", str(hidden_id), "hidden_by_moderation"),
    ]


def test_new_place_hours_flag_only_the_upcoming_events_now_outside_them(
    integration_session_maker: SessionMaker,
) -> None:
    day = (datetime.now(ALMATY) + timedelta(days=3)).date()
    other_day = day + timedelta(days=1)

    def at(on: Any, hour: int) -> datetime:
        return datetime.combine(on, time(hour), tzinfo=ALMATY).astimezone(UTC)

    async def scenario(engine: Any) -> Any:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            place = await seed_place(session, exceptions=[make_exception(uuid4(), day)])
            closed = await seed_event(
                session,
                state=EventState.PUBLISHED,
                location_place_id=place.id,
                start_at=at(day, 12),
                end_at=at(day, 14),
            )
            open_ = await seed_event(
                session,
                state=EventState.PUBLISHED,
                location_place_id=place.id,
                start_at=at(other_day, 12),
                end_at=at(other_day, 14),
            )
            cancelled = await seed_event(
                session,
                state=EventState.CANCELLED,
                location_place_id=place.id,
                start_at=at(day, 12),
                end_at=at(day, 14),
            )
            await session.commit()
        await _deliver(engine, "events.recheck_place_hours", _place_updated(place.id))
        await _deliver(
            engine, "events.recheck_place_hours", _place_updated(place.id, hours_changed=False)
        )
        return [await _outbox(engine, event.id) for event in (closed, open_, cancelled)], place.id

    (closed, open_, cancelled), place_id = _run(integration_session_maker, scenario)

    assert [name for name, _ in closed] == ["events.event.place_hours_conflict_detected"]
    assert closed[0][1]["place_id"] == str(place_id)
    assert open_ == [] and cancelled == []


def test_the_place_payload_the_subscriber_reads_is_the_contract_payload() -> None:
    assert set(_place_updated(uuid4()).payload) == PLACE_UPDATED_KEYS
