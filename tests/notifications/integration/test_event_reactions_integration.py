"""Producer-consumer checks of the event and join reactions (story 20-8; CAP-8, CAP-9;
`notifications.md` §2, §6.2; `_lifecycle.md` T1, T4, T7, T8; BRQ-10 R1, A3, A7).

The events come from the real producer builders (`events` and `participations` domain events)
written through the real `OutboxStore`, so payloads, JSON conversion and `aggregate_seq` are the
ones the worker delivers. The real worker runs the real notification subscribers, the pipeline
and the dispatch job on PostgreSQL; `EventReader` and `AccountReader` are the real adapters over
rows seeded here."""

import asyncio
import functools
from collections.abc import Callable, Coroutine, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.events.envelope import DomainEvent, EventEnvelope
from app.core.dependencies import build_event_registry, build_notification_deps
from app.core.outbox.inbox import SqlAlchemyEventInbox
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.events.domain.enums import EventState, PublishVia
from app.modules.events.domain.events import (
    event_cancelled_event,
    event_changed_event,
    event_hidden_event,
    event_photo_removed_event,
    event_published_event,
    event_unpublished_event,
)
from app.modules.events.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyEventRepository,
)
from app.modules.notifications.application.jobs import build_notification_jobs
from app.modules.notifications.application.subscribers import build_notification_subscribers
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationCheckOffScheduleModel,
    NotificationModel,
)
from app.modules.participations.domain.enums import (
    EndReason,
    ExpiryReason,
    JoinPath,
    ParticipationStatus,
)
from app.modules.participations.domain.events import (
    join_request_approved_event,
    join_request_created_event,
    join_request_declined_event,
    participation_ended_event,
    waitlist_closed_event,
    waitlist_promoted_event,
)
from tests.factories.events import seed_event
from tests.integration_helpers import seed_active_user
from tests.outbox_harness import OutboxHarness
from tests.plans.participations_events import participation, waiting_entry

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
NOW = datetime.now(UTC)
START = NOW + timedelta(days=3)
END = START + timedelta(hours=3)


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


class _World:
    def __init__(self, settings: Any, maker: SessionMaker) -> None:
        self.settings = settings
        self.maker = maker
        self.deps = build_notification_deps(build_event_registry())

    async def users(self, count: int) -> list[UUID]:
        return [await seed_active_user(self.maker) for _ in range(count)]

    async def event(self, organizer_id: UUID, **options: Any) -> UUID:
        async with self.maker() as session:
            event = await seed_event(
                session,
                organizer_id=organizer_id,
                start_at=START,
                end_at=END,
                title="Producer board games",
                **options,
            )
            await session.commit()
            return event.id

    async def emit(self, build: Callable[[Any], DomainEvent], event_id: UUID | None = None) -> None:
        """Writes one producer event; `build` gets the stored event for an `events` builder."""
        async with self.maker() as session:
            stored = (
                None
                if event_id is None
                else await SqlAlchemyEventRepository(session).get_event(event_id)
            )
            await OutboxStore(session, build_event_registry()).emit(build(stored))
            await session.commit()

    async def run_worker(self) -> None:
        async with OutboxHarness(
            self.settings,
            events=build_event_registry(),
            subscribers=build_notification_subscribers(self.deps),
            jobs=build_notification_jobs(self.deps),
        ) as harness:
            await harness.run_until_idle()

    async def notifications(self, user_id: UUID) -> list[NotificationModel]:
        async with self.maker() as session:
            rows = await session.scalars(
                select(NotificationModel)
                .where(NotificationModel.user_id == user_id)
                .order_by(NotificationModel.created_at)
            )
            return list(rows)

    async def schedule(self, event_id: UUID) -> NotificationCheckOffScheduleModel | None:
        async with self.maker() as session:
            return await session.get(NotificationCheckOffScheduleModel, event_id)


@pytest.fixture()
def world(integration_settings: Any, integration_session_maker: SessionMaker) -> _World:
    return _World(integration_settings, integration_session_maker)


def _published(via: PublishVia, *, is_resume: bool = False) -> Callable[[Any], DomainEvent]:
    return lambda event: event_published_event(
        event, via=via, is_resume=is_resume, published_at=NOW, review_round=1
    )


def _changed(
    joined: Sequence[UUID], waitlisted: Sequence[UUID], *, end_changed: bool = False
) -> Callable[[Any], DomainEvent]:
    def build(event: Any) -> DomainEvent:
        old = {
            "start_at": event.start_at,
            "end_at": event.end_at,
            "location_text": "Abay Ave 10, Almaty",
            "meeting_point_text": None,
        }
        new_end = event.end_at + timedelta(hours=1) if end_changed else event.end_at
        new = {**old, "start_at": event.start_at + timedelta(hours=1), "end_at": new_end}
        return event_changed_event(
            event,
            changed_fields=("start_at", "end_at") if end_changed else ("start_at",),
            old=old,
            new=new,
            schedule_or_place_changed=True,
            capacity_old=event.capacity,
            joined_user_ids=tuple(joined),
            waitlisted_user_ids=tuple(waitlisted),
            changed_at=NOW,
        )

    return build


@_async_test
async def test_a_reviewed_publication_tells_the_organizer_and_arms_the_check_off(
    world: _World,
) -> None:
    organizer = await seed_active_user(world.maker)
    event_id = await world.event(organizer)

    await world.emit(_published(PublishVia.REVIEW_APPROVED), event_id)
    await world.run_worker()

    [item] = await world.notifications(organizer)
    assert (item.type, item.variant) == ("event_review_status", "published")
    assert item.params == {"event_title": "Producer board games"}
    assert (item.target_type, item.target_event_id) == ("event", event_id)
    schedule = await world.schedule(event_id)
    assert schedule is not None
    assert (schedule.organizer_id, schedule.status, schedule.fire_at) == (
        organizer,
        "scheduled",
        END,
    )


@_async_test
async def test_a_direct_publication_arms_the_check_off_without_an_item(world: _World) -> None:
    organizer = await seed_active_user(world.maker)
    event_id = await world.event(organizer)

    await world.emit(_published(PublishVia.DIRECT), event_id)
    await world.run_worker()

    assert await world.notifications(organizer) == []
    schedule = await world.schedule(event_id)
    assert schedule is not None and schedule.status == "scheduled"


@_async_test
async def test_a_change_notifies_the_snapshot_merges_and_moves_then_a_cancel_closes_the_schedule(
    world: _World,
) -> None:
    organizer, joined, waitlisted = await world.users(3)
    event_id = await world.event(organizer)
    await world.emit(_published(PublishVia.DIRECT), event_id)

    await world.emit(_changed([joined], [waitlisted]), event_id)
    await world.emit(_changed([joined], [waitlisted], end_changed=True), event_id)
    await world.run_worker()

    for user_id in (joined, waitlisted):
        [item] = await world.notifications(user_id)
        assert item.type == "event_changed"
        assert item.merge_key == f"n4:{event_id}"
        assert item.params["old"] == {"start_at": START.isoformat(), "end_at": END.isoformat()}
        assert set(item.params["new"]) == {"start_at", "end_at"}
        assert "Abay" not in str(item.params)
    assert await world.notifications(organizer) == []
    schedule = await world.schedule(event_id)
    assert schedule is not None and schedule.fire_at == END + timedelta(hours=1)

    await world.emit(
        lambda event: event_cancelled_event(
            event,
            previous_state=EventState.PUBLISHED,
            reason_code="organizer_cancelled",
            reason_text=None,
            cancelled_by="organizer",
            counted_in_reputation=False,
            joined_user_ids=(joined,),
            waitlisted_user_ids=(waitlisted,),
            cancelled_at=NOW,
        ),
        event_id,
    )
    await world.run_worker()

    for user_id in (joined, waitlisted):
        variants = [item.variant for item in await world.notifications(user_id)]
        assert variants == [None, "cancelled"]
    schedule = await world.schedule(event_id)
    assert schedule is not None and schedule.status == "cancelled"


@_async_test
async def test_a_private_event_change_keeps_the_address_out_of_the_item(world: _World) -> None:
    organizer, joined = await world.users(2)
    event_id = await world.event(organizer, audience="private")

    def build(event: Any) -> DomainEvent:
        return event_changed_event(
            event,
            changed_fields=("location",),
            old={
                "start_at": event.start_at,
                "end_at": event.end_at,
                "location_text": "Secret street 1",
                "meeting_point_text": None,
            },
            new={
                "start_at": event.start_at,
                "end_at": event.end_at,
                "location_text": "Secret street 2",
                "meeting_point_text": "Gate",
            },
            schedule_or_place_changed=True,
            capacity_old=event.capacity,
            joined_user_ids=(joined,),
            waitlisted_user_ids=(),
            changed_at=NOW,
        )

    await world.emit(build, event_id)
    await world.run_worker()

    [item] = await world.notifications(joined)
    assert item.params["old"] == {} and item.params["new"] == {}
    assert "Secret" not in str(item.params) and "Gate" not in str(item.params)


@_async_test
async def test_a_hide_an_unpublish_and_a_photo_removal_reach_the_right_people(
    world: _World,
) -> None:
    organizer, joined = await world.users(2)
    event_id = await world.event(organizer)

    await world.emit(
        lambda event: event_hidden_event(
            event,
            reason_kind="moderator",
            reason="rules",
            case_id=None,
            action_id=None,
            matched_stop_word_ids=(),
            joined_user_ids=(joined,),
            waitlisted_user_ids=(),
            hidden_at=NOW,
        ),
        event_id,
    )
    await world.emit(
        lambda event: event_unpublished_event(
            event,
            previous_state=EventState.PUBLISHED,
            reason="rules",
            actor_kind="staff",
            by_account_status=False,
            case_id=None,
            action_id=None,
            joined_user_ids=(joined,),
            waitlisted_user_ids=(),
            unpublished_at=NOW,
        ),
        event_id,
    )
    await world.emit(
        lambda event: event_photo_removed_event(
            event, media_id=uuid4(), reason_code="nudity", removed_at=NOW
        ),
        event_id,
    )
    await world.run_worker()

    # The worker handles the hide and the unpublish independently, so their creation order is not
    # part of the contract: compare the set of variants.
    assert sorted(item.variant for item in await world.notifications(joined)) == [
        "no_longer_available",
        "unpublished",
    ]
    [photo] = await world.notifications(organizer)
    assert (photo.type, photo.variant) == ("event_review_status", "photo_removed")


@_async_test
async def test_the_join_flow_reaches_organizer_requester_and_waitlisted_user(
    world: _World,
) -> None:
    organizer, requester, promoted, released, closed = await world.users(5)
    event_id = await world.event(organizer)
    request = participation(
        event_id, requester, status=ParticipationStatus.PENDING, join_path=JoinPath.APPROVAL
    )
    entry = waiting_entry(event_id, promoted)
    seat = participation(event_id, promoted, join_path=JoinPath.WAITLIST_PROMOTION)
    ended = participation(event_id, released, end_reason=EndReason.RELEASED)

    await world.emit(
        lambda _event: join_request_created_event(
            request, event_title="Producer board games", organizer_id=organizer, created_at=NOW
        )
    )
    await world.emit(
        lambda _event: join_request_approved_event(
            request, outcome="going", waitlist_entry_id=None, decided_at=NOW
        )
    )
    await world.emit(lambda _event: join_request_declined_event(request, decided_at=NOW))
    await world.emit(
        lambda _event: waitlist_promoted_event(
            entry, seat, promoted_at=NOW, confirm_by=NOW + timedelta(hours=24)
        )
    )
    await world.emit(
        lambda _event: participation_ended_event(
            ended, was_confirmed=False, after_organizer_change=False, ended_at=NOW
        )
    )
    await world.emit(
        lambda _event: waitlist_closed_event(
            waiting_entry(event_id, closed), reason=ExpiryReason.EVENT_STARTED, closed_at=NOW
        )
    )
    await world.run_worker()

    [received] = await world.notifications(organizer)
    assert received.type == "join_request_received"
    assert (received.target_type, received.target_event_id) == ("event_requests", event_id)
    decisions = await world.notifications(requester)
    assert sorted(item.variant or "" for item in decisions) == ["approved", "declined"]
    assert {item.target_request_id for item in decisions} == {request.id}
    [promotion] = await world.notifications(promoted)
    assert promotion.type == "waitlist_promoted"
    assert promotion.delivery_status != "held"
    [seat_released] = await world.notifications(released)
    assert (seat_released.type, seat_released.variant) == ("event_cancelled", "seat_released")
    [no_seat] = await world.notifications(closed)
    assert (no_seat.type, no_seat.variant) == ("event_cancelled", "no_seat_at_start")
    for item in (seat_released, no_seat, promotion):
        assert item.params == {"event_title": "Producer board games"}


@_async_test
async def test_a_redelivered_event_makes_no_second_item(world: _World) -> None:
    organizer, joined = await world.users(2)
    event_id = await world.event(organizer)
    await world.emit(
        lambda event: event_cancelled_event(
            event,
            previous_state=EventState.PUBLISHED,
            reason_code="organizer_cancelled",
            reason_text=None,
            cancelled_by="organizer",
            counted_in_reputation=False,
            joined_user_ids=(joined,),
            waitlisted_user_ids=(),
            cancelled_at=NOW,
        ),
        event_id,
    )
    subscriber = next(
        item
        for item in build_notification_subscribers(world.deps)
        if item.name == "notifications.notify_event_cancelled"
    )
    await world.run_worker()

    async with world.maker() as session:
        row = await session.scalar(
            select(OutboxEventModel).where(OutboxEventModel.name == "events.event.cancelled")
        )
        assert row is not None
        envelope = EventEnvelope(
            outbox_id=row.outbox_id,
            name=row.name,
            version=row.version,
            occurred_at=row.occurred_at,
            aggregate_type=row.aggregate_type,
            aggregate_id=row.aggregate_id,
            aggregate_seq=row.aggregate_seq,
            payload=dict(row.payload),
        )
        assert await subscriber.deliver(envelope, session, SqlAlchemyEventInbox(session)) is False
        await session.rollback()
    assert len(await world.notifications(joined)) == 1
