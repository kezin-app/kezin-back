"""`GET /v1/feed` and `GET /v1/feed/count` through the real app, the migrated tables, the users
readers (feed preferences, people), the catalogs reader and Redis; only the ports whose owner is
not built are fakes (`tests.events.read_side_support`).

Every test gives its events a category of its own and filters by it, so rows left by other tests
never reach an assertion."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.common.contracts.event_membership import EventParticipationCounts, ViewerRelation
from app.common.contracts.place_catalog import PlaceSummary
from app.modules.events.domain.enums import EventState, EventType
from app.modules.events.domain.rules.time_groups import time_group
from app.modules.events.infrastructure.persistence.sqlalchemy_repositories import (
    _feed_order,
    _feed_select,
)
from tests.error_contract import assert_error_response
from tests.events.read_side_support import (
    ALMATY_ID,
    INSTANCE,
    Fakes,
    execute_sql,
    seed,
)
from tests.factories.events import point
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)

pytestmark = pytest.mark.integration

FEED = "/v1/feed"
COUNT = "/v1/feed/count"


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _add_category(name: str) -> UUID:
    identifier = uuid4()
    execute_sql(
        "INSERT INTO catalog_categories (id, slug, name_ru, name_kk, name_en, position, state) "
        "VALUES (:id, :slug, :name, :name, :name, 991, 'active')",
        id=identifier,
        slug=f"test-{identifier.hex[:12]}",
        name=name,
    )
    return identifier


def _districts() -> list[UUID]:
    async def operation(session: Any) -> list[UUID]:
        rows = await session.execute(
            text("SELECT id FROM catalog_districts WHERE city_id = :city ORDER BY id LIMIT 2"),
            {"city": ALMATY_ID},
        )
        return list(rows.scalars())

    return run_db_operation(operation)


def _event(category: UUID, **options: Any) -> Any:
    options.setdefault("start_at", _now() + timedelta(days=15))
    options.setdefault("city_id", ALMATY_ID)
    options.setdefault("organizer_id", uuid4())
    return seed(category_id=category, **options)


def _get(
    client: TestClient,
    path: str = FEED,
    user: AuthenticatedUser | None = None,
    headers: dict[str, str] | None = None,
    **params: Any,
) -> Any:
    request_headers = {"X-Client-Instance": INSTANCE, **(headers or {})}
    if user is not None:
        request_headers.update(auth_headers(user.access_token))
    return client.get(path, headers=request_headers, params=params)


def _ids(response: Any) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["event_id"] for item in response.json()["items"]]


@pytest.fixture()
def viewer(integration_client: TestClient, integration_settings: Any) -> AuthenticatedUser:
    return create_authenticated_user(integration_client, integration_settings)


@pytest.fixture()
def category(category_id: UUID) -> UUID:
    return category_id


def test_the_feed_lists_only_public_published_events_of_the_city_that_are_not_over(
    integration_client: TestClient, category: UUID, fakes: Fakes
) -> None:
    now = _now()
    listed = _event(category, start_at=now + timedelta(days=2))
    started_ten_minutes_ago = _event(category, start_at=now - timedelta(minutes=10))
    _event(category, start_at=now - timedelta(minutes=45))
    _event(category, audience=EventType.PRIVATE)
    _event(category, city_id=uuid4())
    for state in (
        EventState.DRAFT,
        EventState.UNDER_REVIEW,
        EventState.HIDDEN,
        EventState.CANCELLED,
        EventState.COMPLETED,
    ):
        _event(category, state=state)
    _event(category, state=EventState.DRAFT, deleted_at=now)

    response = _get(integration_client, category_ids=str(category))

    assert set(_ids(response)) == {str(listed.id), str(started_ten_minutes_ago.id)}
    assert response.json()["pagination"]["total_items"] == 2


def test_an_organizer_who_blocked_the_viewer_is_hidden_but_one_the_viewer_blocked_is_not(
    integration_client: TestClient, viewer: AuthenticatedUser, category: UUID, fakes: Fakes
) -> None:
    blocked_viewer, blocked_by_viewer, other = uuid4(), uuid4(), uuid4()
    fakes.blocks.pairs |= {(blocked_viewer, viewer.id), (viewer.id, blocked_by_viewer)}
    hidden = _event(category, organizer_id=blocked_viewer)
    visible = _event(category, organizer_id=blocked_by_viewer)
    shown = _event(category, organizer_id=other)

    signed_in = _ids(_get(integration_client, user=viewer, category_ids=str(category)))
    guest = _ids(_get(integration_client, category_ids=str(category)))

    assert set(signed_in) == {str(visible.id), str(shown.id)}
    assert set(guest) == {str(hidden.id), str(visible.id), str(shown.id)}


def test_events_come_in_time_group_order_and_each_card_names_the_group_of_its_start(
    integration_client: TestClient, category: UUID, fakes: Fakes
) -> None:
    now = _now()
    starts = [
        now + timedelta(days=days, minutes=minutes)
        for days, minutes in [(9, 0), (0, 20), (5, 0), (1, 0), (2, 0), (3, 0), (4, 0), (14, 0)]
    ]
    events = [_event(category, start_at=start) for start in starts]

    items = _get(integration_client, category_ids=str(category), limit=20).json()["items"]

    expected = sorted(events, key=lambda event: (_group_rank(event.start_at, now), event.start_at))
    assert [item["event_id"] for item in items] == [str(event.id) for event in expected]
    by_id = {str(event.id): event for event in events}
    for item in items:
        assert item["time_group"] == time_group(by_id[item["event_id"]].start_at, now).value


def _group_rank(start_at: datetime, now: datetime) -> int:
    return ["today", "tomorrow", "this_weekend", "later"].index(time_group(start_at, now).value)


def test_a_personalized_feed_ranks_by_interest_then_district_then_start_and_excludes_nothing(
    integration_client: TestClient, viewer: AuthenticatedUser, fakes: Fakes
) -> None:
    liked, other = _add_category("Chess"), _add_category("Hiking")
    near, far = _districts()
    execute_sql(
        "UPDATE users SET interest_ids = CAST(:ids AS uuid[]) WHERE id = :id",
        ids=[str(liked)],
        id=viewer.id,
    )
    base = _now() + timedelta(days=15)
    plain_early = _event(other, start_at=base)
    plain_late = _event(other, start_at=base + timedelta(hours=1))
    liked_far = _event(liked, start_at=base + timedelta(hours=2), district_id=far)
    liked_near_late = _event(liked, start_at=base + timedelta(hours=4), district_id=near)
    liked_near_early = _event(liked, start_at=base + timedelta(hours=3), district_id=near)
    categories = f"{liked},{other}"

    response = _get(
        integration_client,
        user=viewer,
        category_ids=categories.split(","),
        district_id=str(near),
    )

    assert _ids(response) == [
        str(event.id)
        for event in (liked_near_early, liked_near_late, liked_far, plain_early, plain_late)
    ]


def test_a_guest_is_ranked_by_the_interests_of_the_device_and_the_near_point_breaks_ties(
    integration_client: TestClient, fakes: Fakes
) -> None:
    liked, other = _add_category("Chess"), _add_category("Hiking")
    base = _now() + timedelta(days=15)
    plain = _event(other, start_at=base)
    far = _event(
        liked, start_at=base + timedelta(hours=1), location_point=point("POINT(77.20 43.40)")
    )
    near = _event(
        liked, start_at=base + timedelta(hours=2), location_point=point("POINT(76.93 43.26)")
    )

    response = _get(
        integration_client,
        category_ids=[str(liked), str(other)],
        ranking_interest_ids=str(liked),
        near_lat=43.2567,
        near_lng=76.9286,
    )

    assert _ids(response) == [str(near.id), str(far.id), str(plain.id)]


def test_the_non_personalized_feed_and_the_start_at_sort_order_by_start_and_filter_by_district(
    integration_client: TestClient, viewer: AuthenticatedUser, fakes: Fakes
) -> None:
    liked, other = _add_category("Chess"), _add_category("Hiking")
    near, far = _districts()
    base = _now() + timedelta(days=15)
    early = _event(other, start_at=base, district_id=near)
    late = _event(liked, start_at=base + timedelta(hours=2), district_id=near)
    _event(liked, start_at=base + timedelta(hours=1), district_id=far)
    categories = [str(liked), str(other)]

    by_mode = _get(
        integration_client,
        mode="non_personalized",
        ranking_interest_ids=str(liked),
        district_id=str(near),
        category_ids=categories,
    )
    by_sort_key = _get(
        integration_client,
        sort_key="start_at",
        ranking_interest_ids=str(liked),
        district_id=str(near),
        category_ids=categories,
    )

    assert _ids(by_mode) == _ids(by_sort_key) == [str(early.id), str(late.id)]


def test_the_filters_narrow_the_selection_and_the_count_always_equals_the_total(
    integration_client: TestClient, category: UUID, fakes: Fakes
) -> None:
    other = _add_category("Hiking")
    near, far = _districts()
    day = _now() + timedelta(days=20)
    full = _event(category, start_at=day, languages=["kk"], district_id=near)
    free = _event(
        category, start_at=day + timedelta(days=1), languages=["ru", "en"], district_id=far
    )
    elsewhere = _event(other, start_at=day + timedelta(days=2), languages=["kk"])
    fakes.membership.counts[full.id] = EventParticipationCounts(full.id, 9, 0, 0, 0, 0, 0)
    almaty_day = free.start_at.astimezone(UTC).date()
    both = [str(category), str(other)]

    cases: dict[str, tuple[dict[str, Any], set[UUID]]] = {
        "category": ({"category_ids": [str(other)]}, {elsewhere.id}),
        "languages": ({"category_ids": both, "languages": ["kk"]}, {full.id, elsewhere.id}),
        "any language": (
            {"category_ids": both, "languages": ["en", "kk"]},
            {full.id, free.id, elsewhere.id},
        ),
        "free seats": ({"category_ids": both, "has_free_seats": True}, {free.id, elsewhere.id}),
        "date": (
            {"category_ids": both, "date_from": str(almaty_day), "date_to": str(almaty_day)},
            {free.id},
        ),
        "district": (
            {"category_ids": both, "district_id": str(near), "mode": "non_personalized"},
            {full.id},
        ),
    }

    for name, (params, expected) in cases.items():
        feed = _get(integration_client, limit=20, **params)
        count = _get(
            integration_client, COUNT, **{k: v for k, v in params.items() if k not in ("mode",)}
        )
        assert {UUID(value) for value in _ids(feed)} == expected, name
        assert feed.json()["pagination"]["total_items"] == count.json()["count"] == len(expected), (
            name
        )


def test_a_page_is_cut_from_the_ordered_selection_and_the_limit_is_capped_for_apps(
    integration_client: TestClient, category: UUID, fakes: Fakes
) -> None:
    base = _now() + timedelta(days=15)
    events = [_event(category, start_at=base + timedelta(hours=hour)) for hour in range(22)]

    first = _get(integration_client, category_ids=str(category), limit=50)
    web = _get(
        integration_client,
        headers={"X-Client-Platform": "web"},
        category_ids=str(category),
        limit=50,
    )
    second = _get(integration_client, category_ids=str(category), page_number=2)

    assert len(_ids(first)) == 20
    assert first.json()["pagination"]["limit"] == 20
    assert len(_ids(web)) == 22
    assert _ids(second) == [str(events[20].id), str(events[21].id)]
    assert second.json()["pagination"]["has_previous"] is True
    assert second.json()["pagination"]["total_items"] == 22


def test_a_guest_card_has_no_viewer_state_and_a_signed_in_card_has_the_viewers_own(
    integration_client: TestClient, viewer: AuthenticatedUser, category: UUID, fakes: Fakes
) -> None:
    place_id, media_id = uuid4(), uuid4()
    fakes.places.places[place_id] = PlaceSummary(
        place_id,
        ALMATY_ID,
        None,
        "venue",
        "Cafe",
        "Board Cafe",
        "Abay 10",
        43.25,
        76.92,
        None,
        None,
        False,
    )
    fakes.media.add(media_id)
    going = _event(category, location_place_id=place_id, capacity=6)
    waitlisted = _event(category, start_at=_now() + timedelta(days=16))
    saved = _event(
        category,
        start_at=_now() + timedelta(days=17),
        restriction_gender="female",
        restriction_justification="comfort_and_trust_in_group",
    )
    execute_sql(
        "INSERT INTO event_photos (id, event_id, media_id, alt_text, position) "
        "VALUES (:id, :event, :media, 'A table', 0)",
        id=uuid4(),
        event=going.id,
        media=media_id,
    )
    execute_sql(
        "INSERT INTO event_saves (user_id, event_id, created_at) VALUES (:user, :event, now())",
        user=viewer.id,
        event=saved.id,
    )
    fakes.membership.relate(viewer.id, going.id, ViewerRelation.GOING)
    fakes.membership.relate(
        viewer.id, waitlisted.id, ViewerRelation.WAITLISTED, waitlist_position=3
    )
    fakes.membership.counts[going.id] = EventParticipationCounts(going.id, 5, 0, 0, 0, 0, 0)

    guest = _get(integration_client, category_ids=str(category), headers={"Accept-Language": "en"})
    signed_in = _get(
        integration_client,
        user=viewer,
        category_ids=str(category),
        headers={"Accept-Language": "en"},
    )

    guest_cards = {card["event_id"]: card for card in guest.json()["items"]}
    cards = {card["event_id"]: card for card in signed_in.json()["items"]}
    assert all("viewer" not in card for card in guest_cards.values())
    assert cards[str(going.id)]["viewer"] == {
        "is_saved": False,
        "participation_status": "going",
        "waitlist_position": None,
    }
    assert cards[str(waitlisted.id)]["viewer"]["waitlist_position"] == 3
    assert cards[str(saved.id)]["viewer"]["is_saved"] is True
    card = guest_cards[str(going.id)]
    assert (card["capacity"], card["joined_count"], card["seats_left"], card["is_full"]) == (
        6,
        5,
        0,
        True,
    )
    assert card["location_label"] == "Board Cafe"
    assert card["cover"]["media_id"] == str(media_id)
    assert card["category"]["name"] == "Board games"
    assert card["restriction_label"] is None
    assert guest_cards[str(waitlisted.id)]["location_label"] == "Abay Ave 10, Almaty"
    assert guest_cards[str(saved.id)]["restriction_label"] is not None


def test_the_cache_headers_follow_the_audience(
    integration_client: TestClient, viewer: AuthenticatedUser, category: UUID, fakes: Fakes
) -> None:
    guest = _get(integration_client, category_ids=str(category))
    signed_in = _get(integration_client, user=viewer, category_ids=str(category))
    count = _get(integration_client, COUNT, category_ids=str(category))

    assert guest.headers["Cache-Control"] == "public, max-age=300"
    assert signed_in.headers["Cache-Control"] == "private, no-store"
    assert count.headers["Cache-Control"] == "public, max-age=300"


def test_an_unknown_city_and_an_unknown_sort_key_are_refused(
    integration_client: TestClient, fakes: Fakes
) -> None:
    assert_error_response(
        _get(integration_client, city_id=str(uuid4())), status=422, error_code="CITY_INVALID"
    )
    assert_error_response(
        _get(integration_client, COUNT, city_id=str(uuid4())), status=422, error_code="CITY_INVALID"
    )
    assert_error_response(
        _get(integration_client, sort_key="created_at"), status=422, error_code="INVALID_SORT_KEY"
    )


def test_the_approximate_location_is_never_logged(
    integration_client: TestClient, category: UUID, fakes: Fakes, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    response = _get(
        integration_client, category_ids=str(category), near_lat=43.2512, near_lng=76.9123
    )

    assert response.status_code == 200
    # The test client logs its own request line; every other logger belongs to the server.
    server_log = "\n".join(
        record.getMessage() for record in caplog.records if not record.name.startswith("httpx")
    )
    assert "request_completed" in server_log
    for fragment in ("43.2512", "76.9123", "43.25", "76.91", "near_lat"):
        assert fragment not in server_log


def test_the_feed_query_is_served_by_the_feed_indexes(
    integration_client: TestClient, category: UUID, fakes: Fakes
) -> None:
    from app.modules.events.domain.entities import FeedCriteria

    now = _now()
    criteria = FeedCriteria(
        city_id=ALMATY_ID,
        now=now,
        starts_after=now - timedelta(minutes=30),
        excluded_organizer_ids=frozenset(),
        category_ids=(),
        languages=(),
        date_from=None,
        date_to=None,
        district_id=None,
        query=None,
        ranking=None,
    )
    statement = _feed_select(criteria).order_by(*_feed_order(criteria))

    async def explain(session: Any) -> str:
        await session.execute(text("SET LOCAL enable_seqscan = off"))
        compiled = statement.compile(
            dialect=session.bind.dialect, compile_kwargs={"literal_binds": True}
        )
        rows = await session.execute(text(f"EXPLAIN {compiled}"))
        return "\n".join(rows.scalars())

    plan = run_db_operation(explain)
    # With sequential scans off the planner may pick any partial feed index; none of them is a
    # table scan, and the filter on city and start is answered from an index.
    assert "Seq Scan" not in plan
    assert "Index" in plan and "ix_events_" in plan, plan
