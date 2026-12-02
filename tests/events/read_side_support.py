"""Support for the events read-side API tests (stories 14-4 to 14-7): real app, migrated tables
and Redis, with fakes only for the ports whose owner is not built (participations, blocks,
invitations, places, attendances) and for media.

The fakes answer from plain dictionaries a test fills in; nothing here stands in for the SQL
under test (the events tables, the catalogs and the users rows are real).
"""

from collections.abc import Collection, Generator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, time
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.common.contracts.attendance_stats import ProfileAttendanceStats
from app.common.contracts.event_join_rights import JoinRight
from app.common.contracts.event_membership import (
    ConfirmationState,
    EventParticipationCounts,
    JoinAvailability,
    UserEventRelation,
    ViewerRelation,
)
from app.common.contracts.media import MediaImageValue
from app.common.contracts.organizer_event_stats import OrganizerEventStats
from app.common.contracts.place_catalog import (
    PlaceAvailabilityStatus,
    PlaceDayHoursValue,
    PlaceSummary,
    TimeIntervalValue,
)
from app.core.dependencies import (
    get_attendance_stats_reader,
    get_block_reader,
    get_event_join_right_reader,
    get_event_membership_reader,
    get_media_reader,
    get_organizer_event_stats_reader,
    get_place_catalog_reader,
)
from tests.factories.events import seed_event
from tests.integration_helpers import SEED_CITY_ID, run_db_operation

ALMATY_ID = SEED_CITY_ID
INSTANCE = "synthetic-instance-0007"


@dataclass
class FakeMembership:
    """`EventMembershipReader` answers a test sets: relations, counts and availability."""

    relations: dict[tuple[UUID, UUID], UserEventRelation] = field(default_factory=dict)
    counts: dict[UUID, EventParticipationCounts] = field(default_factory=dict)
    availability: dict[UUID, JoinAvailability] = field(default_factory=dict)

    def relate(
        self,
        user_id: UUID,
        event_id: UUID,
        relation: ViewerRelation,
        waitlist_position: int | None = None,
    ) -> None:
        self.relations[(user_id, event_id)] = UserEventRelation(
            event_id=event_id,
            relation=relation,
            participation_id=uuid4(),
            waitlist_position=waitlist_position,
            confirmation=ConfirmationState.NONE,
        )

    async def get_user_relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        return {
            event_id: self.relations[(user_id, event_id)]
            for event_id in event_ids
            if (user_id, event_id) in self.relations
        }

    async def get_counts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventParticipationCounts]:
        return {
            event_id: self.counts[event_id] for event_id in event_ids if event_id in self.counts
        }

    async def get_join_availability(
        self, event_ids: Sequence[UUID], viewer_id: UUID
    ) -> Mapping[UUID, JoinAvailability]:
        return {
            event_id: self.availability.get(event_id, JoinAvailability.JOIN)
            for event_id in event_ids
        }


@dataclass
class FakeBlocks:
    """`BlockReader`: `pairs` holds (blocker, blocked); one direction only."""

    pairs: set[tuple[UUID, UUID]] = field(default_factory=set)

    async def has_blocked(self, blocker_id: UUID, blocked_id: UUID) -> bool:
        return (blocker_id, blocked_id) in self.pairs

    async def get_blocker_ids(self, user_id: UUID) -> frozenset[UUID]:
        return frozenset(blocker for blocker, blocked in self.pairs if blocked == user_id)

    async def get_blocked_ids(self, user_id: UUID) -> frozenset[UUID]:
        return frozenset(blocked for blocker, blocked in self.pairs if blocker == user_id)


@dataclass
class FakeJoinRights:
    granted: set[tuple[UUID, UUID]] = field(default_factory=set)

    async def get_join_right(self, event_id: UUID, user_id: UUID) -> JoinRight:
        if (event_id, user_id) in self.granted:
            return JoinRight(granted=True, via="invitation")
        return JoinRight(granted=False, via=None)


@dataclass
class FakeEventStats:
    stats: dict[UUID, OrganizerEventStats] = field(default_factory=dict)

    async def get_stats(self, user_ids: Sequence[UUID]) -> Mapping[UUID, OrganizerEventStats]:
        return {user_id: self.stats[user_id] for user_id in user_ids if user_id in self.stats}


@dataclass
class FakeAttendanceStats:
    stats: dict[UUID, ProfileAttendanceStats] = field(default_factory=dict)

    async def get_profile_stats(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, ProfileAttendanceStats]:
        return {user_id: self.stats[user_id] for user_id in user_ids if user_id in self.stats}


@dataclass
class FakePlaces:
    places: dict[UUID, PlaceSummary] = field(default_factory=dict)
    requested_dates: list[date] = field(default_factory=list)

    async def get_places(
        self, place_ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, PlaceSummary]:
        return {
            place_id: self.places[place_id] for place_id in place_ids if place_id in self.places
        }

    async def get_day_hours(
        self, place_id: UUID, on_date: date, language: str
    ) -> PlaceDayHoursValue:
        self.requested_dates.append(on_date)
        return PlaceDayHoursValue(
            date=on_date,
            is_closed=False,
            intervals=(TimeIntervalValue(opens=time(10, 0), closes=time(0, 0)),),
            access_note="Entry by pass",
            checked_at=date(2026, 11, 20),
        )

    async def check_availability(
        self, place_id: UUID, start_at: Any, end_at: Any
    ) -> PlaceAvailabilityStatus:
        return PlaceAvailabilityStatus.OPEN


@dataclass
class FakeMedia:
    images: dict[UUID, MediaImageValue] = field(default_factory=dict)

    def add(self, media_id: UUID, alt_text: str | None = "Stored alt") -> None:
        self.images[media_id] = MediaImageValue(
            media_id=media_id,
            url=f"https://cdn.example.test/{media_id}.jpg",
            alt_text=alt_text,
            width=800,
            height=600,
        )

    async def get_images(self, media_ids: Collection[UUID]) -> Mapping[UUID, MediaImageValue]:
        return {
            media_id: self.images[media_id] for media_id in media_ids if media_id in self.images
        }

    async def get_restricted_images(
        self, media_ids: Collection[UUID], ttl_seconds: int = 300
    ) -> Mapping[UUID, MediaImageValue]:
        return await self.get_images(media_ids)


@dataclass
class Fakes:
    membership: FakeMembership
    blocks: FakeBlocks
    join_rights: FakeJoinRights
    event_stats: FakeEventStats
    attendance_stats: FakeAttendanceStats
    places: FakePlaces
    media: FakeMedia


@pytest.fixture()
def fakes(integration_client: TestClient) -> Generator[Fakes]:
    """The not-yet-built ports of the read side, bound for the test client."""
    bound = Fakes(
        membership=FakeMembership(),
        blocks=FakeBlocks(),
        join_rights=FakeJoinRights(),
        event_stats=FakeEventStats(),
        attendance_stats=FakeAttendanceStats(),
        places=FakePlaces(),
        media=FakeMedia(),
    )
    application: Any = integration_client.app
    overrides: dict[Any, Any] = {
        get_event_membership_reader: lambda: bound.membership,
        get_block_reader: lambda: bound.blocks,
        get_event_join_right_reader: lambda: bound.join_rights,
        get_organizer_event_stats_reader: lambda: bound.event_stats,
        get_attendance_stats_reader: lambda: bound.attendance_stats,
        get_place_catalog_reader: lambda: bound.places,
        get_media_reader: lambda: bound.media,
    }
    application.dependency_overrides.update(overrides)
    try:
        yield bound
    finally:
        for dependency in overrides:
            application.dependency_overrides.pop(dependency, None)


def execute_sql(statement: str, **params: Any) -> None:
    async def operation(session: Any) -> None:
        await session.execute(text(statement), params)
        await session.commit()

    run_db_operation(operation)


@pytest.fixture()
def category_id() -> Generator[UUID]:
    """One active catalog category named in three languages; catalog tables keep their rows
    between tests, so it is removed."""
    identifier = uuid4()
    execute_sql(
        "INSERT INTO catalog_categories (id, slug, name_ru, name_kk, name_en, position, state) "
        "VALUES (:id, 'test-boardgames', 'Настолки', 'Үстел ойындары', 'Board games', 990, 'active')",
        id=identifier,
    )
    try:
        yield identifier
    finally:
        execute_sql("DELETE FROM catalog_categories WHERE slug LIKE 'test-%'")


def almaty_district_id() -> UUID:
    async def operation(session: Any) -> UUID:
        row = await session.execute(
            text("SELECT id FROM catalog_districts WHERE city_id = :city LIMIT 1"),
            {"city": ALMATY_ID},
        )
        return row.scalar_one()

    return run_db_operation(operation)


def seed(**options: Any) -> Any:
    """Insert one event row (see `tests.factories.events.event_values`) and return its model."""

    async def operation(session: Any) -> Any:
        event = await seed_event(session, **options)
        await session.commit()
        session.expunge(event)
        return event

    return run_db_operation(operation)
