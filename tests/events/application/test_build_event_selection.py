import asyncio
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.feed_preferences import FeedPreferences
from app.common.exceptions.base import ApplicationError
from app.modules.events.application.dto import FeedQueryDto
from app.modules.events.application.operations.build_event_selection_operation import (
    build_event_selection,
)
from app.modules.events.domain.entities import FeedCriteria
from app.modules.events.domain.enums import EventLanguage, FeedMode

NOW = datetime(2026, 12, 2, 7, 0, tzinfo=UTC)
DEFAULT_CITY = uuid4()
OTHER_CITY = uuid4()
PROFILE_CITY = uuid4()
INACTIVE_CITY = uuid4()


class FakeCatalogs:
    async def get_default_city_id(self) -> UUID:
        return DEFAULT_CITY

    async def get_cities(self, ids: Sequence[UUID], language: str) -> dict[UUID, CatalogItemValue]:
        active = {DEFAULT_CITY, OTHER_CITY, PROFILE_CITY}
        return {
            city_id: CatalogItemValue(city_id, "City", "city", city_id in active)
            for city_id in ids
            if city_id in active | {INACTIVE_CITY}
        }


class FakeBlocks:
    def __init__(self, blockers: frozenset[UUID] = frozenset()) -> None:
        self._blockers = blockers

    async def get_blocker_ids(self, user_id: UUID) -> frozenset[UUID]:
        return self._blockers


class FakePreferences:
    def __init__(self, preferences: FeedPreferences) -> None:
        self._preferences = preferences

    async def get_feed_preferences(self, user_id: UUID) -> FeedPreferences:
        return self._preferences


def _query(**changes: Any) -> FeedQueryDto:
    values: dict[str, Any] = {
        "page_number": 1,
        "limit": 20,
        "sort_key": "relevance",
        "city_id": None,
        "district_id": None,
        "near_lat": None,
        "near_lng": None,
        "mode": None,
        "ranking_interest_ids": (),
        "category_ids": (),
        "date_from": None,
        "date_to": None,
        "languages": (),
        "has_free_seats": False,
        "query": None,
    }
    values.update(changes)
    return FeedQueryDto(**values)


def _build(
    query: FeedQueryDto,
    *,
    viewer_id: UUID | None = None,
    ranked: bool = True,
    blockers: frozenset[UUID] = frozenset(),
    preferences: FeedPreferences | None = None,
) -> FeedCriteria:
    return asyncio.run(
        build_event_selection(
            query=query,
            viewer_id=viewer_id,
            now=NOW,
            ranked=ranked,
            catalogs=FakeCatalogs(),  # type: ignore[arg-type]
            blocks=FakeBlocks(blockers),  # type: ignore[arg-type]
            preferences=FakePreferences(  # type: ignore[arg-type]
                preferences or FeedPreferences("personalized", (), None, None)
            ),
        )
    )


def test_a_guest_without_a_city_gets_the_default_city_and_the_30_minute_grace() -> None:
    criteria = _build(_query())

    assert criteria.city_id == DEFAULT_CITY
    assert criteria.starts_after == NOW - timedelta(minutes=30)
    assert criteria.excluded_organizer_ids == frozenset()


def test_a_user_without_a_city_gets_the_profile_city_and_an_explicit_city_wins() -> None:
    viewer = uuid4()
    preferences = FeedPreferences("personalized", (), PROFILE_CITY, None)

    assert _build(_query(), viewer_id=viewer, preferences=preferences).city_id == PROFILE_CITY
    assert (
        _build(_query(city_id=OTHER_CITY), viewer_id=viewer, preferences=preferences).city_id
        == OTHER_CITY
    )


@pytest.mark.parametrize("city_id", [uuid4(), INACTIVE_CITY])
def test_an_unknown_or_inactive_city_is_refused(city_id: UUID) -> None:
    with pytest.raises(ApplicationError) as error:
        _build(_query(city_id=city_id))

    assert error.value.code == "CITY_INVALID"


def test_an_unknown_sort_key_is_refused_for_the_feed_but_not_for_a_count() -> None:
    with pytest.raises(ApplicationError) as error:
        _build(_query(sort_key="created_at"))
    assert error.value.code == "INVALID_SORT_KEY"

    assert _build(_query(sort_key=None), ranked=False).ranking is None


def test_the_users_who_blocked_the_viewer_are_excluded_as_organizers() -> None:
    blocker = uuid4()

    criteria = _build(_query(), viewer_id=uuid4(), blockers=frozenset({blocker}))

    assert criteria.excluded_organizer_ids == {blocker}


def test_a_guest_is_ranked_by_the_device_interests_and_the_district_only_ranks() -> None:
    interest, district = uuid4(), uuid4()

    criteria = _build(_query(ranking_interest_ids=(interest,), district_id=district))

    assert criteria.ranking is not None
    assert criteria.ranking.interest_ids == (interest,)
    assert criteria.ranking.district_id == district
    assert criteria.district_id is None


def test_a_signed_in_user_is_ranked_by_the_stored_interests_and_ignores_the_device_ones() -> None:
    stored, device = uuid4(), uuid4()
    preferences = FeedPreferences("personalized", (stored,), None, None)

    criteria = _build(
        _query(ranking_interest_ids=(device,)), viewer_id=uuid4(), preferences=preferences
    )

    assert criteria.ranking is not None
    assert criteria.ranking.interest_ids == (stored,)


@pytest.mark.parametrize(
    ("sort_key", "stored_mode", "guest_mode"),
    [
        ("relevance", "non_personalized", None),
        ("start_at", "personalized", None),
        ("relevance", None, FeedMode.NON_PERSONALIZED),
    ],
)
def test_without_ranking_the_district_is_a_filter(
    sort_key: str, stored_mode: str | None, guest_mode: FeedMode | None
) -> None:
    district = uuid4()
    viewer = uuid4() if stored_mode else None
    preferences = FeedPreferences(stored_mode, (uuid4(),), None, None) if stored_mode else None  # type: ignore[arg-type]

    criteria = _build(
        _query(sort_key=sort_key, district_id=district, mode=guest_mode),
        viewer_id=viewer,
        preferences=preferences,
    )

    assert criteria.ranking is None
    assert criteria.district_id == district


def test_the_mode_of_a_signed_in_user_is_the_stored_one_whatever_the_request_says() -> None:
    preferences = FeedPreferences("non_personalized", (uuid4(),), None, None)

    criteria = _build(
        _query(mode=FeedMode.PERSONALIZED), viewer_id=uuid4(), preferences=preferences
    )

    assert criteria.ranking is None


def test_a_count_or_search_never_ranks_and_always_filters_by_district() -> None:
    district = uuid4()

    criteria = _build(_query(district_id=district), ranked=False)

    assert criteria.ranking is None
    assert criteria.district_id == district


def test_the_filters_pass_through_to_the_criteria() -> None:
    category = uuid4()

    criteria = _build(
        _query(
            category_ids=(category,),
            languages=(EventLanguage.KK,),
            date_from=date(2026, 12, 5),
            date_to=date(2026, 12, 9),
            query="chess",
        )
    )

    assert criteria.category_ids == (category,)
    assert criteria.languages == (EventLanguage.KK,)
    assert (criteria.date_from, criteria.date_to) == (date(2026, 12, 5), date(2026, 12, 9))
    assert criteria.query == "chess"


@pytest.mark.parametrize(("sort_key", "title_first"), [("relevance", True), ("start_at", False)])
def test_a_search_never_ranks_by_profile_or_groups_by_time(
    sort_key: str, title_first: bool
) -> None:
    district = uuid4()
    stored = FeedPreferences("personalized", (uuid4(),), None, None)
    query = _query(sort_key=sort_key, district_id=district, query="chess")

    criteria = asyncio.run(
        build_event_selection(
            query=query,
            viewer_id=uuid4(),
            now=NOW,
            ranked=False,
            search=True,
            catalogs=FakeCatalogs(),  # type: ignore[arg-type]
            blocks=FakeBlocks(),  # type: ignore[arg-type]
            preferences=FakePreferences(stored),  # type: ignore[arg-type]
        )
    )

    assert criteria.ranking is None
    assert criteria.group_by_time is False
    assert criteria.title_match_first is title_first
    assert criteria.district_id == district


def test_a_search_refuses_an_unknown_sort_key() -> None:
    with pytest.raises(ApplicationError) as error:
        asyncio.run(
            build_event_selection(
                query=_query(sort_key="created_at", query="chess"),
                viewer_id=None,
                now=NOW,
                ranked=False,
                search=True,
                catalogs=FakeCatalogs(),  # type: ignore[arg-type]
                blocks=FakeBlocks(),  # type: ignore[arg-type]
                preferences=FakePreferences(FeedPreferences("personalized", (), None, None)),  # type: ignore[arg-type]
            )
        )

    assert error.value.code == "INVALID_SORT_KEY"
