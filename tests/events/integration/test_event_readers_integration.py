"""The events-owned read ports over PostgreSQL: `EventReader`, `OrganizerEventStatsReader`,
`EventActivityReader` and the personal data export provider (story 14-3)."""

import asyncio
import functools
import json
from collections.abc import Callable, Coroutine, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.event_membership import (
    ConfirmationState,
    UserEventRelation,
    ViewerRelation,
)
from app.common.contracts.media import MediaImageValue
from app.common.contracts.place_catalog import PlaceSummary
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.events.domain.enums import CancelReasonCode, EventState, EventType
from app.modules.events.infrastructure.integrations.no_places_catalog_reader import (
    NoPlacesCatalogReader,
)
from app.modules.events.infrastructure.persistence.sqlalchemy_models import EventSaveModel
from app.modules.events.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyEventRepository,
)
from app.modules.events.public.event_activity_reader import EventsEventActivityReader
from app.modules.events.public.event_reader import EventsEventReader
from app.modules.events.public.organizer_event_stats_reader import (
    EventsOrganizerEventStatsReader,
)
from app.modules.events.public.personal_data_export_service import (
    EventsPersonalDataExportService,
)
from tests.factories.events import NOW, make_change, point, seed_event

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


class _Media:
    def __init__(self, visible: set[UUID]) -> None:
        self.visible = visible

    async def get_images(self, media_ids: Any) -> Mapping[UUID, MediaImageValue]:
        return {
            media_id: MediaImageValue(media_id, f"https://cdn/{media_id}", None, 10, 10)
            for media_id in media_ids
            if media_id in self.visible
        }

    async def get_restricted_images(self, media_ids: Any, ttl_seconds: int = 300) -> Any:
        raise NotImplementedError


class _Memberships:
    def __init__(self, going: set[UUID] | None = None) -> None:
        self.going = going or set()

    async def get_user_relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        return {
            event_id: UserEventRelation(
                event_id=event_id,
                relation=ViewerRelation.GOING if event_id in self.going else ViewerRelation.NONE,
                participation_id=None,
                waitlist_position=None,
                confirmation=ConfirmationState.NONE,
            )
            for event_id in event_ids
        }


class _Places(NoPlacesCatalogReader):
    def __init__(self, places: Mapping[UUID, str]) -> None:
        self.places = places

    async def get_places(
        self, place_ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, PlaceSummary]:
        return {
            place_id: PlaceSummary(
                place_id=place_id,
                city_id=uuid4(),
                district_id=None,
                kind="venue",
                kind_label="Venue",
                name=self.places[place_id],
                address="Somewhere",
                lat=43.2,
                lng=76.9,
                cover_media_id=None,
                cover_alt_text=None,
                is_archived=False,
            )
            for place_id in place_ids
            if place_id in self.places
        }


def _reader(
    session: AsyncSession,
    *,
    visible: set[UUID] | None = None,
    going: set[UUID] | None = None,
    places: Mapping[UUID, str] | None = None,
) -> EventsEventReader:
    return EventsEventReader(
        SqlAlchemyEventRepository(session),
        _Memberships(going),  # type: ignore[arg-type]
        _Media(visible or set()),  # type: ignore[arg-type]
        _Places(places or {}),
        clock=lambda: NOW,
    )


@_async_test
async def test_get_events_returns_the_facts_of_stored_events_only(
    integration_session_maker: SessionMaker,
) -> None:
    place_id, hidden_media, shown_media = uuid4(), uuid4(), uuid4()
    async with integration_session_maker() as session:
        event = await seed_event(
            session,
            location_place_id=place_id,
            location_point=point("POINT(76.95 43.25)"),
            restriction_age_min=21,
            restriction_gender="female",
            restriction_justification="comfort_and_trust_in_group",
            meeting_point_address="By the fountain",
            meeting_point_point=point(),
        )
        from tests.factories.events import make_photo

        session.add(make_photo(event.id, 0, media_id=hidden_media))
        session.add(make_photo(event.id, 1, media_id=shown_media))
        session.add(make_change(event.id, changed_at=NOW - timedelta(days=2)))
        session.add(make_change(event.id, changed_at=NOW - timedelta(days=1)))
        deleted = await seed_event(
            session, state=EventState.DRAFT, ever_published=False, deleted_at=NOW
        )
        await session.flush()
        reader = _reader(session, visible={shown_media}, places={place_id: "Central Park"})

        facts = await reader.get_events([event.id, deleted.id, uuid4()])
        single = await reader.get_event(event.id)
        missing = await reader.get_event(deleted.id)
        await session.rollback()

    assert set(facts) == {event.id}
    fact = facts[event.id]
    assert single == fact and missing is None
    assert (fact.organizer_id, fact.type, fact.state) == (
        event.organizer_id,
        "public",
        "published",
    )
    assert fact.location_text == "Abay Ave 10, Almaty"
    assert (round(fact.location_lat, 2), round(fact.location_lng, 2)) == (43.25, 76.95)
    assert fact.meeting_point_text == "By the fountain"
    assert fact.place_name == "Central Park" and fact.place_id == place_id
    assert fact.restriction is not None
    assert (fact.restriction.age_min, fact.restriction.gender) == (21, "female")
    assert fact.restriction.justification == "comfort_and_trust_in_group"
    # The first photo is hidden by media, so the next visible one is the cover.
    assert fact.cover_media_id == shown_media
    assert fact.last_material_change_at == NOW - timedelta(days=1)
    assert fact.first_published_at == event.first_published_at
    assert fact.review_round == 0


@_async_test
async def test_an_event_without_restriction_place_or_visible_photo_has_none_of_them(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        event = await seed_event(session, photos=2)
        facts = await _reader(session).get_events([event.id])
        await session.rollback()

    fact = facts[event.id]
    assert fact.restriction is None
    assert (fact.place_id, fact.place_name, fact.cover_media_id) == (None, None, None)
    assert fact.last_material_change_at is None


@_async_test
async def test_viewer_summaries_show_the_private_address_only_to_those_who_may_see_it(
    integration_session_maker: SessionMaker,
) -> None:
    organizer_id, member_id, stranger_id = uuid4(), uuid4(), uuid4()
    async with integration_session_maker() as session:
        private = await seed_event(session, audience=EventType.PRIVATE, organizer_id=organizer_id)
        public = await seed_event(session, audience=EventType.PUBLIC)
        reader = _reader(session, going={private.id})
        ids = [private.id, public.id]

        organizer_view = await reader.get_viewer_summaries(ids, organizer_id, "en")
        member_view = await reader.get_viewer_summaries(ids, member_id, "en")
        stranger_reader = _reader(session)
        stranger_view = await stranger_reader.get_viewer_summaries(ids, stranger_id, "en")
        await session.rollback()

    assert organizer_view[private.id].place_text == "Abay Ave 10, Almaty"
    assert member_view[private.id].place_text == "Abay Ave 10, Almaty"
    assert stranger_view[private.id].place_text is None
    assert stranger_view[public.id].place_text == "Abay Ave 10, Almaty"
    ref = stranger_view[private.id].ref
    assert (ref.event_id, ref.type, ref.state, ref.title) == (
        private.id,
        "private",
        "published",
        "Evening board games",
    )
    assert stranger_view[private.id].cancellation_reason is None


@_async_test
async def test_the_cancellation_reason_is_localized_and_free_text_is_kept(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        weather = await seed_event(
            session,
            state=EventState.CANCELLED,
            cancel_reason_code=CancelReasonCode.WEATHER_OR_FORCE_MAJEURE.value,
        )
        other = await seed_event(
            session,
            state=EventState.CANCELLED,
            cancel_reason_code=CancelReasonCode.OTHER.value,
            cancel_reason_text="The host fell ill",
        )
        reader = _reader(session)
        english = await reader.get_viewer_summaries([weather.id, other.id], uuid4(), "en")
        russian = await reader.get_viewer_summaries([weather.id, other.id], uuid4(), "ru")
        await session.rollback()

    assert english[weather.id].cancellation_reason == "Weather or force majeure"
    assert russian[weather.id].cancellation_reason == "Погода или форс-мажор"
    assert english[other.id].cancellation_reason == "The host fell ill"
    assert russian[other.id].cancellation_reason == "The host fell ill"


@_async_test
async def test_upcoming_events_of_an_organizer_are_those_not_started_and_not_deleted(
    integration_session_maker: SessionMaker,
) -> None:
    organizer_id = uuid4()
    soon, later = NOW + timedelta(days=1), NOW + timedelta(days=5)
    async with integration_session_maker() as session:
        published = await seed_event(
            session, organizer_id=organizer_id, start_at=later, end_at=later + timedelta(hours=2)
        )
        review = await seed_event(
            session,
            organizer_id=organizer_id,
            state=EventState.UNDER_REVIEW,
            start_at=soon,
            end_at=soon + timedelta(hours=2),
        )
        returned = await seed_event(
            session, organizer_id=organizer_id, state=EventState.DRAFT, ever_published=True
        )
        never_published = await seed_event(
            session, organizer_id=organizer_id, state=EventState.DRAFT, ever_published=False
        )
        cancelled = await seed_event(session, organizer_id=organizer_id, state=EventState.CANCELLED)
        started = await seed_event(
            session,
            organizer_id=organizer_id,
            start_at=NOW - timedelta(hours=1),
            end_at=NOW + timedelta(hours=1),
        )
        await seed_event(session, state=EventState.PUBLISHED)  # someone else's
        reader = _reader(session)

        ids = await reader.list_upcoming_event_ids_by_organizer(organizer_id)
        await session.rollback()

    assert set(ids) == {published.id, review.id, returned.id}
    assert not {never_published.id, cancelled.id, started.id} & set(ids)
    assert ids[0] == review.id  # soonest first


@_async_test
async def test_recommended_ids_are_public_published_upcoming_events_in_the_categories(
    integration_session_maker: SessionMaker,
) -> None:
    city_id, category_id = uuid4(), uuid4()
    start = NOW + timedelta(days=2)
    async with integration_session_maker() as session:
        first = await seed_event(
            session,
            city_id=city_id,
            category_id=category_id,
            start_at=start,
            end_at=start + timedelta(hours=1),
        )
        second_start = start + timedelta(days=1)
        second = await seed_event(
            session,
            city_id=city_id,
            category_id=category_id,
            start_at=second_start,
            end_at=second_start + timedelta(hours=1),
        )
        await seed_event(
            session, city_id=city_id, category_id=category_id, audience=EventType.PRIVATE
        )
        await seed_event(session, city_id=city_id, category_id=category_id, state=EventState.HIDDEN)
        await seed_event(session, city_id=city_id)  # another category
        await seed_event(session, category_id=category_id)  # another city
        reader = _reader(session)

        both = await reader.list_recommended_event_ids(city_id, [category_id], NOW, 10)
        limited = await reader.list_recommended_event_ids(city_id, [category_id], NOW, 1)
        later = await reader.list_recommended_event_ids(
            city_id, [category_id], start + timedelta(hours=12), 10
        )
        none = await reader.list_recommended_event_ids(city_id, [], NOW, 10)
        await session.rollback()

    assert list(both) == [first.id, second.id]
    assert list(limited) == [first.id]
    assert list(later) == [second.id]
    assert list(none) == []


@_async_test
async def test_organizer_stats_follow_the_counting_rules(
    integration_session_maker: SessionMaker,
) -> None:
    organizer_id, nobody = uuid4(), uuid4()
    recent, old = NOW - timedelta(days=10), NOW - timedelta(days=120)
    reasons = CancelReasonCode
    async with integration_session_maker() as session:
        await seed_event(session, organizer_id=organizer_id)  # published once
        await seed_event(session, organizer_id=organizer_id, state=EventState.COMPLETED)
        await seed_event(session, organizer_id=organizer_id, state=EventState.COMPLETED)
        await seed_event(  # counted
            session,
            organizer_id=organizer_id,
            state=EventState.CANCELLED,
            cancelled_at=recent,
            cancel_reason_code=reasons.ORGANIZER_CANNOT_ATTEND.value,
        )
        await seed_event(  # force majeure is shown separately
            session,
            organizer_id=organizer_id,
            state=EventState.CANCELLED,
            cancelled_at=recent,
            cancel_reason_code=reasons.WEATHER_OR_FORCE_MAJEURE.value,
        )
        await seed_event(  # not counted (zero joined)
            session,
            organizer_id=organizer_id,
            state=EventState.CANCELLED,
            cancelled_at=recent,
            cancellation_counted=False,
        )
        await seed_event(  # outside the 90 days
            session, organizer_id=organizer_id, state=EventState.CANCELLED, cancelled_at=old
        )
        await seed_event(  # never published: not created
            session, organizer_id=organizer_id, state=EventState.DRAFT, ever_published=False
        )
        edited = await seed_event(session, organizer_id=organizer_id)
        session.add(make_change(edited.id, counted_as_cancellation=True, changed_at=recent))
        session.add(make_change(edited.id, counted_as_cancellation=True, changed_at=old))
        session.add(make_change(edited.id, counted_as_cancellation=False, changed_at=recent))
        await session.flush()
        reader = EventsOrganizerEventStatsReader(SqlAlchemyEventRepository(session), lambda: NOW)

        stats = await reader.get_stats([organizer_id, nobody])
        empty = await reader.get_stats([])
        await session.rollback()

    mine = stats[organizer_id]
    assert mine.events_created == 8  # every event but the never-published draft
    assert mine.events_held == 2
    assert mine.cancellations_90d == 2  # one counted cancellation and one counted edit
    assert mine.force_majeure_cancellations_90d == 1
    assert stats[nobody].events_created == 0 and stats[nobody].cancellations_90d == 0
    assert empty == {}


@_async_test
async def test_the_activity_counts_only_upcoming_published_public_events(
    integration_session_maker: SessionMaker,
) -> None:
    place_id, other_place, city_id, category_id = uuid4(), uuid4(), uuid4(), uuid4()
    async with integration_session_maker() as session:
        await seed_event(
            session, location_place_id=place_id, city_id=city_id, category_id=category_id
        )
        await seed_event(
            session, location_place_id=place_id, city_id=city_id, category_id=category_id
        )
        await seed_event(
            session, location_place_id=place_id, city_id=city_id, audience=EventType.PRIVATE
        )
        await seed_event(
            session, location_place_id=place_id, city_id=city_id, state=EventState.UNDER_REVIEW
        )
        await seed_event(
            session,
            location_place_id=place_id,
            city_id=city_id,
            start_at=NOW - timedelta(days=1),
            end_at=NOW - timedelta(hours=20),
        )
        await seed_event(session, location_place_id=other_place)
        reader = EventsEventActivityReader(SqlAlchemyEventRepository(session), lambda: NOW)

        by_place = await reader.count_upcoming_public_events_by_place(
            [place_id, other_place, uuid4()]
        )
        by_category = await reader.count_upcoming_public_events_by_category(city_id)
        await session.rollback()

    assert sorted(by_place.values()) == [0, 1, 2]
    assert by_place[place_id] == 2 and by_place[other_place] == 1
    assert by_category == {category_id: 2}


@_async_test
async def test_a_database_failure_fails_closed() -> None:
    from sqlalchemy.exc import OperationalError

    class Failing:
        async def list_upcoming_ids_by_organizer(self, *args: Any) -> Any:
            raise OperationalError("select", {}, Exception("down"))

    broken = EventsEventReader(
        Failing(),  # type: ignore[arg-type]
        _Memberships(),  # type: ignore[arg-type]
        _Media(set()),  # type: ignore[arg-type]
        _Places({}),
    )
    with pytest.raises(DependencyUnavailableError):
        await broken.list_upcoming_event_ids_by_organizer(uuid4())


@_async_test
async def test_the_export_holds_only_the_requesting_users_events_and_saves(
    integration_session_maker: SessionMaker,
) -> None:
    user_id, other_id = uuid4(), uuid4()

    @asynccontextmanager
    async def sessions() -> Any:
        async with integration_session_maker() as session:
            yield session

    async with integration_session_maker() as seeding:
        own = await seed_event(seeding, organizer_id=user_id, title="My own picnic", photos=1)
        seeding.add(make_change(own.id, old_values={"start_at": "2026-12-04T12:00:00+00:00"}))
        foreign = await seed_event(seeding, organizer_id=other_id, title="Someone else's walk")
        await seed_event(
            seeding,
            organizer_id=user_id,
            title="Removed draft",
            state=EventState.DRAFT,
            ever_published=False,
            deleted_at=NOW,
        )
        seeding.add(EventSaveModel(user_id=user_id, event_id=foreign.id, created_at=NOW))
        seeding.add(EventSaveModel(user_id=other_id, event_id=own.id, created_at=NOW))
        await seeding.commit()
    provider = EventsPersonalDataExportService(sessions, SqlAlchemyEventRepository)
    section = await provider.export_user_data(user_id)
    text = json.dumps(section, ensure_ascii=False)

    assert provider.module == "events"
    organized = section["organized_events"]
    assert isinstance(organized, list) and len(organized) == 1
    event = organized[0]
    assert event["title"] == "My own picnic"
    assert event["photo_alt_texts"] == ["A table"]
    assert len(event["edit_history"]) == 1
    assert event["edit_history"][0]["previous_values"] == {"start_at": "2026-12-04T12:00:00+00:00"}
    assert section["saved_events"] == [{"event_id": str(foreign.id), "saved_at": NOW.isoformat()}]
    for foreign_text in ("Someone else's walk", "Removed draft", str(other_id)):
        assert foreign_text not in text
