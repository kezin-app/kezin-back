"""`SqlAlchemyEventRepository` and the membership adapter over the events table."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.clock import utc_now
from app.common.contracts.event_membership import JoinAvailability
from app.modules.events.domain.entities import EventCost, EventRestriction
from app.modules.events.domain.enums import (
    CancelReasonCode,
    EventLanguage,
    EventState,
    EventType,
    JoinPolicy,
    RestrictionGender,
    RestrictionJustification,
    SkillLevel,
)
from app.modules.events.infrastructure.integrations.no_participations_membership_reader import (
    NoParticipationsMembershipReader,
)
from app.modules.events.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyEventRepository,
)
from tests.factories.events import point, seed_event

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


@_async_test
async def test_the_membership_facts_are_the_columns_of_existing_events(
    integration_session_maker: SessionMaker,
) -> None:
    organizer_id = uuid4()
    async with integration_session_maker() as session:
        event = await seed_event(
            session,
            organizer_id=organizer_id,
            capacity=6,
            join_policy=JoinPolicy.APPROVAL,
            audience=EventType.PRIVATE,
        )
        facts = await SqlAlchemyEventRepository(session).get_membership_facts([event.id, uuid4()])
        await session.rollback()

    assert set(facts) == {event.id}
    fact = facts[event.id]
    assert fact.organizer_id == organizer_id
    assert (fact.state, fact.capacity, fact.join_policy) == (
        EventState.PUBLISHED,
        6,
        JoinPolicy.APPROVAL,
    )


@_async_test
async def test_a_deleted_event_has_no_facts_and_no_ids_give_nothing(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        event = await seed_event(
            session, state=EventState.DRAFT, ever_published=False, deleted_at=utc_now()
        )
        repository = SqlAlchemyEventRepository(session)

        assert await repository.get_membership_facts([event.id]) == {}
        assert await repository.get_membership_facts([]) == {}
        await session.rollback()


@_async_test
async def test_the_adapter_reads_seats_and_availability_through_the_repository(
    integration_session_maker: SessionMaker,
) -> None:
    viewer_id = uuid4()
    async with integration_session_maker() as session:
        upcoming = await seed_event(
            session,
            capacity=8,
            start_at=utc_now() + timedelta(days=2),
            end_at=utc_now() + timedelta(days=2, hours=2),
        )
        own = await seed_event(session, organizer_id=viewer_id)
        reader = NoParticipationsMembershipReader(SqlAlchemyEventRepository(session))

        counts = await reader.get_counts([upcoming.id])
        availability = await reader.get_join_availability([upcoming.id, own.id], viewer_id)
        await session.rollback()

    assert counts[upcoming.id].seats_left == 7
    assert availability == {
        upcoming.id: JoinAvailability.JOIN
        if upcoming.join_policy == JoinPolicy.OPEN.value
        else JoinAvailability.REQUEST,
        own.id: JoinAvailability.MEMBER,
    }


@_async_test
async def test_an_event_is_read_with_its_points_restriction_cost_and_cancellation(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        event = await seed_event(
            session,
            state=EventState.CANCELLED,
            meeting_point_address="Main gate",
            meeting_point_point=point("POINT(76.95 43.25)"),
            meeting_point_note="By the fountain",
            restriction_age_min=21,
            restriction_gender="male",
            restriction_justification="comfort_and_trust_in_group",
            cost_amount_kzt=1500,
            cost_covers="Hall rent",
            skill_level="advanced",
            languages=["kk", "en"],
            cancel_reason_code="other",
            cancel_reason_text="Rain",
        )

        loaded = await SqlAlchemyEventRepository(session).get_event(event.id)
        await session.rollback()

    assert loaded is not None
    assert loaded.state is EventState.CANCELLED
    assert (loaded.location_point.latitude, loaded.location_point.longitude) == pytest.approx(
        (43.2567, 76.9286)
    )
    assert loaded.meeting_point is not None
    assert loaded.meeting_point.address == "Main gate"
    assert loaded.meeting_point.note == "By the fountain"
    assert (loaded.meeting_point.point.latitude, loaded.meeting_point.point.longitude) == (
        pytest.approx((43.25, 76.95))
    )
    assert loaded.restriction == EventRestriction(
        age_min=21,
        age_max=None,
        gender=RestrictionGender.MALE,
        justification=RestrictionJustification.COMFORT_AND_TRUST_IN_GROUP,
    )
    assert loaded.cost == EventCost(amount_kzt=1500, covers="Hall rent", how_paid=None)
    assert loaded.skill_level is SkillLevel.ADVANCED
    assert loaded.languages == (EventLanguage.KK, EventLanguage.EN)
    assert loaded.cancellation is not None
    assert loaded.cancellation.reason_code is CancelReasonCode.OTHER
    assert loaded.cancellation.reason_text == "Rain"
    assert loaded.cancellation.counted is True


@_async_test
async def test_an_event_without_optional_parts_has_none_of_them(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        event = await seed_event(session)

        loaded = await SqlAlchemyEventRepository(session).get_event(event.id)
        await session.rollback()

    assert loaded is not None
    assert (loaded.meeting_point, loaded.restriction, loaded.cost, loaded.cancellation) == (
        None,
        None,
        None,
        None,
    )
    assert loaded.review_reasons is None


@_async_test
async def test_a_deleted_or_unknown_event_is_not_read(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        deleted = await seed_event(
            session, state=EventState.DRAFT, ever_published=False, deleted_at=utc_now()
        )
        repository = SqlAlchemyEventRepository(session)

        assert await repository.get_event(deleted.id) is None
        assert await repository.get_event(uuid4()) is None
        await session.rollback()


@_async_test
async def test_photos_are_listed_in_cover_order_and_saves_are_per_user(
    integration_session_maker: SessionMaker,
) -> None:
    saver = uuid4()
    async with integration_session_maker() as session:
        event = await seed_event(session, photos=3, saved_by=[saver])
        other = await seed_event(session)
        repository = SqlAlchemyEventRepository(session)

        photos = await repository.list_photos(event.id)

        assert [photo.position for photo in photos] == [0, 1, 2]
        assert await repository.list_photos(other.id) == []
        assert await repository.is_saved(saver, event.id) is True
        assert await repository.is_saved(saver, other.id) is False
        assert await repository.is_saved(uuid4(), event.id) is False
        await session.rollback()
