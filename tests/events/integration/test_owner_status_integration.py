"""The users and participations events events consumes (`_lifecycle.md` T13; BRQ-13 A6, A7, A10,
AC7; BRQ-02 S5.1, AC8; BRQ-04 A8; Decisions Q-EVENTS-15, Q-EVENTS-16).

The users payloads come from the users event builders through the outbox JSON conversion, so a
change on the producer side breaks these tests. participations is not built: its payload follows
`_events.md` and the key set is asserted."""

import asyncio
from collections.abc import Callable, Coroutine
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.common.events.envelope import EventEnvelope
from app.common.events.json_safe import to_json_safe
from app.core.dependencies import build_subscribers
from app.core.outbox.models import OutboxEventModel
from app.modules.events.domain.enums import EventState
from app.modules.events.infrastructure.persistence.sqlalchemy_models import (
    EventChangeModel,
    EventModel,
)
from app.modules.users.domain.entities import (
    AccountStatusChange,
    DeletionRequested,
    DerivedAccountStatus,
)
from app.modules.users.domain.enums import DeletionEventReason, StatusChangeCause, UserStatus
from app.modules.users.domain.events import (
    user_deletion_requested_event,
    user_status_changed_event,
)
from tests.factories.events import seed_event

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
STATUS = "events.apply_owner_status"
DELETION = "events.cancel_events_of_deleted_user"
LEAVE = "events.count_leave_after_change"
ENDED_KEYS = {
    "participation_id", "event_id", "user_id", "end_reason", "was_confirmed",
    "after_organizer_change", "ended_at",
}  # fmt: skip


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
        aggregate_type="user",
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=to_json_safe(payload, "payload"),
    )


def _status_changed(
    user_id: UUID, status: UserStatus, previous: UserStatus, cause: StatusChangeCause
) -> EventEnvelope:
    event = user_status_changed_event(
        AccountStatusChange(
            user_id=user_id,
            previous_status=previous,
            derived=DerivedAccountStatus(
                status=status, status_until=None, status_reason_code=None, status_case_id=None
            ),
            cause=cause,
            authorization_version=2,
            at=datetime.now(UTC),
        )
    )
    return _envelope(event.name, event.version, dict(event.payload))


def _deletion_requested(user_id: UUID) -> EventEnvelope:
    event = user_deletion_requested_event(
        DeletionRequested(
            user_id=user_id,
            requested_at=datetime.now(UTC),
            scheduled_for=date.today() + timedelta(days=30),
            reason=DeletionEventReason.USER,
        )
    )
    return _envelope(event.name, event.version, dict(event.payload))


def _ended(event_id: UUID, ended_at: datetime, **overrides: Any) -> EventEnvelope:
    payload: dict[str, Any] = {
        "participation_id": uuid4(),
        "event_id": event_id,
        "user_id": uuid4(),
        "end_reason": "self",
        "was_confirmed": True,
        "after_organizer_change": True,
        "ended_at": ended_at,
    }
    payload.update(overrides)
    return _envelope("participations.participation.ended", 1, payload)


async def _deliver(engine: Any, name: str, envelope: EventEnvelope) -> None:
    subscriber = {item.name: item for item in build_subscribers()}[name]
    async with AsyncSession(engine) as session:
        await subscriber.handle(envelope, session)
        await session.commit()


async def _seed(engine: Any, organizer_id: UUID, **options: Any) -> UUID:
    options.setdefault("start_at", datetime.now(UTC) + timedelta(days=3))
    options.setdefault("end_at", options["start_at"] + timedelta(hours=3))
    async with AsyncSession(engine, expire_on_commit=False) as session:
        event = await seed_event(session, organizer_id=organizer_id, **options)
        await session.commit()
        return event.id


async def _rows(engine: Any, *event_ids: UUID) -> list[EventModel]:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        rows = await session.execute(select(EventModel).where(EventModel.id.in_(event_ids)))
        by_id = {row.id: row for row in rows.scalars()}
        return [by_id[event_id] for event_id in event_ids]


async def _outbox(engine: Any, event_id: UUID) -> list[tuple[str, dict[str, Any]]]:
    async with AsyncSession(engine) as session:
        rows = await session.execute(
            select(OutboxEventModel)
            .where(OutboxEventModel.payload["event_id"].astext == str(event_id))
            .order_by(OutboxEventModel.aggregate_seq)
        )
        return [(row.name, dict(row.payload)) for row in rows.scalars()]


def test_a_suspension_unpublishes_future_and_review_events_and_a_revert_resumes_them(
    integration_session_maker: SessionMaker,
) -> None:
    owner = uuid4()

    async def scenario(engine: Any) -> Any:
        published = await _seed(engine, owner, state=EventState.PUBLISHED)
        in_review = await _seed(engine, owner, state=EventState.UNDER_REVIEW, ever_published=False)
        started = await _seed(
            engine,
            owner,
            state=EventState.PUBLISHED,
            start_at=datetime.now(UTC) - timedelta(minutes=10),
        )
        other = await _seed(engine, uuid4(), state=EventState.PUBLISHED)
        await _deliver(
            engine,
            STATUS,
            _status_changed(
                owner, UserStatus.SUSPENDED, UserStatus.ACTIVE, StatusChangeCause.MODERATION_APPLIED
            ),
        )
        suspended = await _rows(engine, published, in_review, started, other)
        unpublished = await _outbox(engine, published)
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
        return (
            suspended,
            unpublished,
            await _rows(engine, published, in_review),
            await _outbox(engine, published),
        )

    suspended, unpublished, resumed, outbox = _run(integration_session_maker, scenario)

    assert [(row.state, row.unpublished_by_account_status) for row in suspended] == [
        ("draft", True),
        ("draft", True),
        ("published", False),
        ("published", False),
    ]
    name, payload = unpublished[-1]
    assert name == "events.event.unpublished"
    assert (payload["by_account_status"], payload["actor_kind"]) == (True, "system")
    assert payload["previous_state"] == "published"
    # The never-published review event stays a returned draft; the published one resumes.
    assert [(row.state, row.unpublished_by_account_status) for row in resumed] == [
        ("published", False),
        ("draft", True),
    ]
    assert outbox[-1][0] == "events.event.published"
    assert (outbox[-1][1]["via"], outbox[-1][1]["is_resume"]) == ("reinstated", True)


def test_a_suspension_that_ends_keeps_returned_drafts_and_a_late_revert_keeps_them_frozen(
    integration_session_maker: SessionMaker,
) -> None:
    owner = uuid4()

    async def scenario(engine: Any) -> Any:
        ended = await _seed(engine, owner, state=EventState.PUBLISHED)
        late = await _seed(
            engine,
            owner,
            state=EventState.DRAFT,
            ever_published=True,
            unpublished_by_account_status=True,
            start_at=datetime.now(UTC) - timedelta(minutes=5),
        )
        await _deliver(
            engine,
            STATUS,
            _status_changed(
                owner, UserStatus.SUSPENDED, UserStatus.ACTIVE, StatusChangeCause.MODERATION_APPLIED
            ),
        )
        await _deliver(
            engine,
            STATUS,
            _status_changed(
                owner, UserStatus.ACTIVE, UserStatus.SUSPENDED, StatusChangeCause.MODERATION_ENDED
            ),
        )
        after_end = await _rows(engine, ended)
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
        return after_end, await _rows(engine, late)

    after_end, late = _run(integration_session_maker, scenario)

    assert (after_end[0].state, after_end[0].unpublished_by_account_status) == ("draft", True)
    assert late[0].state == "draft"


def test_a_deletion_request_cancels_future_events_without_counting_them(
    integration_session_maker: SessionMaker,
) -> None:
    owner = uuid4()

    async def scenario(engine: Any) -> Any:
        published = await _seed(engine, owner, state=EventState.PUBLISHED)
        in_review = await _seed(engine, owner, state=EventState.UNDER_REVIEW, ever_published=False)
        returned = await _seed(engine, owner, state=EventState.DRAFT, ever_published=True)
        never_published = await _seed(engine, owner, state=EventState.DRAFT, ever_published=False)
        await _deliver(engine, DELETION, _deletion_requested(owner))
        return (
            await _rows(engine, published, in_review, returned, never_published),
            await _outbox(engine, published),
        )

    rows, outbox = _run(integration_session_maker, scenario)

    assert [row.state for row in rows] == ["cancelled", "cancelled", "cancelled", "draft"]
    assert {(row.cancel_reason_code, row.cancelled_by) for row in rows[:3]} == {
        ("account_deleted", "system")
    }
    assert not any(row.cancellation_counted for row in rows[:3])
    name, payload = outbox[-1]
    assert name == "events.event.cancelled"
    assert (payload["cancelled_by"], payload["counted_in_reputation"]) == ("system", False)


def test_confirmed_leaves_after_a_late_change_count_it_as_a_cancellation(
    integration_session_maker: SessionMaker,
) -> None:
    changed_at = datetime.now(UTC) - timedelta(minutes=30)

    async def scenario(engine: Any) -> Any:
        event_id = await _seed(engine, uuid4(), state=EventState.PUBLISHED)
        change_id = uuid4()
        async with AsyncSession(engine) as session:
            session.add(
                EventChangeModel(
                    id=change_id,
                    event_id=event_id,
                    changed_fields=["start_at"],
                    old_values={},
                    changed_at=changed_at,
                    within_two_hours_of_start=True,
                    confirmed_count_at_change=3,
                )
            )
            await session.commit()
        later = changed_at + timedelta(minutes=5)
        await _deliver(engine, LEAVE, _ended(event_id, later))
        await _deliver(engine, LEAVE, _ended(event_id, later, was_confirmed=False))
        await _deliver(engine, LEAVE, _ended(event_id, later, end_reason="released"))
        await _deliver(engine, LEAVE, _ended(event_id, changed_at - timedelta(minutes=1)))
        async with AsyncSession(engine) as session:
            first = await session.get(EventChangeModel, change_id)
            assert first is not None
            snapshot = (first.left_after_change_count, first.counted_as_cancellation)
        await _deliver(engine, LEAVE, _ended(event_id, later))
        async with AsyncSession(engine) as session:
            second = await session.get(EventChangeModel, change_id)
            assert second is not None
            return snapshot, (second.left_after_change_count, second.counted_as_cancellation)

    first, second = _run(integration_session_maker, scenario)

    assert first == (1, False)
    assert second == (2, True)


def test_the_ended_payload_the_subscriber_reads_is_the_contract_payload() -> None:
    assert set(_ended(uuid4(), datetime.now(UTC)).payload) == ENDED_KEYS
