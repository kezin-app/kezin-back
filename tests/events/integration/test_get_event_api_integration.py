"""`GET /v1/events/{event_id}` through the real app, the migrated tables, the users readers, the
catalogs reader and Redis; only the ports whose owner is not built are fakes
(`tests.events.read_side_support`). Every audience, every state and the cache, rate-limit and
privacy rules of the operation."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.common.contracts.attendance_stats import ProfileAttendanceStats
from app.common.contracts.event_membership import (
    EventParticipationCounts,
    JoinAvailability,
    ViewerRelation,
)
from app.common.contracts.organizer_event_stats import OrganizerEventStats
from app.common.contracts.place_catalog import PlaceSummary
from app.modules.events.domain.enums import (
    CancelReasonCode,
    EventState,
    EventType,
    JoinPolicy,
)
from app.modules.users.domain.enums import UserStatus
from tests.error_contract import assert_error_response
from tests.events.read_side_support import (
    ALMATY_ID,
    INSTANCE,
    Fakes,
    almaty_district_id,
    seed,
)
from tests.factories.events import NOW as FACTORY_NOW
from tests.factories.events import point
from tests.integration_helpers import AuthenticatedUser, auth_headers, create_authenticated_user

pytestmark = pytest.mark.integration

PATH = "/v1/events/{}"


@pytest.fixture()
def organizer(integration_client: TestClient, integration_settings: Any) -> AuthenticatedUser:
    return create_authenticated_user(integration_client, integration_settings)


@pytest.fixture()
def viewer(integration_client: TestClient, integration_settings: Any) -> AuthenticatedUser:
    return create_authenticated_user(integration_client, integration_settings)


def _future(days: int = 3) -> datetime:
    return datetime.now(UTC).replace(microsecond=0) + timedelta(days=days)


def _event(organizer: AuthenticatedUser, category: UUID, **options: Any) -> Any:
    options.setdefault("start_at", _future())
    return seed(organizer_id=organizer.id, category_id=category, city_id=ALMATY_ID, **options)


def _get(client: TestClient, event_id: UUID, user: AuthenticatedUser | None = None, **kwargs: Any):
    headers = {"X-Client-Instance": INSTANCE, **kwargs.pop("headers", {})}
    if user is not None:
        headers.update(auth_headers(user.access_token))
    return client.get(PATH.format(event_id), headers=headers, **kwargs)


def _assert_not_found(response: Any) -> None:
    assert_error_response(response, status=404, error_code="EVENT_NOT_FOUND")


def test_a_guest_reads_a_public_event_and_the_response_may_be_shared_for_five_minutes(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(organizer, category_id)
    fakes.membership.counts[event.id] = EventParticipationCounts(event.id, 4, 5, 3, 1, 2, 1)

    response = _get(integration_client, event.id, headers={"Accept-Language": "en"})

    assert response.status_code == 200
    body = response.json()
    assert body["audience"] == "guest"
    assert body["event_id"] == str(event.id)
    assert body["category"] == {"id": str(category_id), "name": "Board games"}
    assert body["location"]["city"]["id"] == str(ALMATY_ID)
    assert body["location"]["address"]["text"] == "Abay Ave 10, Almaty"
    assert body["location"]["address"]["point"] == pytest.approx({"lat": 43.2567, "lng": 76.9286})
    assert body["location"]["place"] is None
    assert (body["capacity"], body["joined_count"], body["seats_left"], body["is_full"]) == (
        10,
        4,
        5,
        False,
    )
    assert body["join_policy"] == "open"
    assert body["languages"] == ["ru"]
    assert body["cancellation"] is None
    assert "viewer" not in body
    assert response.headers["Cache-Control"] == "public, max-age=300"
    assert "Accept-Language" in response.headers["Vary"].split(", ")


def test_the_guest_page_has_no_participant_identity_and_no_organizer_only_fields(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(organizer, category_id)
    participant = uuid4()
    fakes.membership.counts[event.id] = EventParticipationCounts(event.id, 1, 8, 1, 0, 0, 0)
    fakes.membership.relate(participant, event.id, ViewerRelation.GOING)

    body = _get(integration_client, event.id).json()

    assert str(participant) not in json.dumps(body)
    for key in ("participation_counts", "available_actions", "review", "return_reason"):
        assert key not in body
    assert set(body["organizer"]) == {
        "person",
        "is_commercial",
        "events_created",
        "events_attended",
        "attendance_rate_percent",
        "cancellations_90d",
        "force_majeure_cancellations_90d",
    }


def test_the_organizer_block_carries_the_public_stats_and_nulls_before_a_recorded_event(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(organizer, category_id)
    fakes.event_stats.stats[organizer.id] = OrganizerEventStats(7, 4, 2, 1)

    block = _get(integration_client, event.id).json()["organizer"]

    assert block["person"]["user_id"] == str(organizer.id)
    assert block["events_created"] == 7
    assert (block["attendance_rate_percent"], block["events_attended"]) == (None, 0)
    assert (block["cancellations_90d"], block["force_majeure_cancellations_90d"]) == (None, None)

    fakes.attendance_stats.stats[organizer.id] = ProfileAttendanceStats(5, 4, 20, 18, 90)

    block = _get(integration_client, event.id).json()["organizer"]

    assert block["events_attended"] == 5
    assert block["attendance_rate_percent"] == 90
    assert (block["cancellations_90d"], block["force_majeure_cancellations_90d"]) == (2, 1)


def test_a_signed_in_user_who_is_not_a_member_gets_the_public_page_with_the_join_button(
    integration_client: TestClient,
    organizer: AuthenticatedUser,
    viewer: AuthenticatedUser,
    category_id: UUID,
    fakes: Fakes,
) -> None:
    event = _event(organizer, category_id)
    fakes.membership.availability[event.id] = JoinAvailability.JOIN_WAITLIST

    response = _get(integration_client, event.id, viewer)

    assert response.status_code == 200
    body = response.json()
    assert body["audience"] == "public"
    assert body["viewer"] == {
        "is_saved": False,
        "participation_status": None,
        "waitlist_position": None,
        "join_availability": "join_waitlist",
    }
    assert response.headers["Cache-Control"] == "private, no-store"


def test_the_viewer_state_tells_if_the_event_is_saved_and_a_pending_request(
    integration_client: TestClient,
    organizer: AuthenticatedUser,
    viewer: AuthenticatedUser,
    category_id: UUID,
    fakes: Fakes,
) -> None:
    event = _event(organizer, category_id, saved_by=[viewer.id])
    fakes.membership.relate(viewer.id, event.id, ViewerRelation.PENDING)

    body = _get(integration_client, event.id, viewer).json()

    assert body["audience"] == "public"
    assert body["viewer"]["is_saved"] is True
    assert body["viewer"]["participation_status"] == "pending"


def test_the_join_button_is_whatever_participations_says(
    integration_client: TestClient,
    organizer: AuthenticatedUser,
    viewer: AuthenticatedUser,
    category_id: UUID,
    fakes: Fakes,
) -> None:
    event = _event(organizer, category_id, join_policy=JoinPolicy.OPEN)
    for availability in JoinAvailability:
        fakes.membership.availability[event.id] = availability

        body = _get(integration_client, event.id, viewer).json()

        assert body["viewer"]["join_availability"] == availability.value


def test_a_going_participant_of_a_private_event_gets_the_member_page_with_every_detail(
    integration_client: TestClient,
    organizer: AuthenticatedUser,
    viewer: AuthenticatedUser,
    category_id: UUID,
    fakes: Fakes,
) -> None:
    event = _event(
        organizer,
        category_id,
        audience=EventType.PRIVATE,
        meeting_point_address="Main gate",
        meeting_point_point=point("POINT(76.93 43.26)"),
        meeting_point_note="By the fountain",
    )
    fakes.membership.relate(viewer.id, event.id, ViewerRelation.GOING)
    fakes.membership.availability[event.id] = JoinAvailability.MEMBER

    response = _get(integration_client, event.id, viewer)

    assert response.status_code == 200
    body = response.json()
    assert body["audience"] == "member"
    assert body["type"] == "private"
    assert body["description"].startswith("Bring a favourite")
    assert body["location"]["address"]["text"] == "Abay Ave 10, Almaty"
    assert body["meeting_point"]["address"]["text"] == "Main gate"
    assert body["meeting_point"]["note"] == "By the fountain"
    assert body["viewer"]["participation_status"] == "going"
    assert body["viewer"]["join_availability"] == "member"
    assert response.headers["Cache-Control"] == "private, no-store"


@pytest.mark.parametrize(
    "setup",
    ["pending", "waitlisted", "invitation"],
)
def test_a_private_event_shows_a_viewer_with_a_request_a_waitlist_entry_or_a_right_only_its_title(
    integration_client: TestClient,
    organizer: AuthenticatedUser,
    viewer: AuthenticatedUser,
    category_id: UUID,
    fakes: Fakes,
    setup: str,
) -> None:
    event = _event(organizer, category_id, audience=EventType.PRIVATE)
    if setup == "pending":
        fakes.membership.relate(viewer.id, event.id, ViewerRelation.PENDING)
    elif setup == "waitlisted":
        fakes.membership.relate(viewer.id, event.id, ViewerRelation.WAITLISTED, waitlist_position=3)
    else:
        fakes.join_rights.granted.add((event.id, viewer.id))
    fakes.membership.availability[event.id] = JoinAvailability.REQUEST

    body = _get(integration_client, event.id, viewer).json()

    assert body["audience"] == "restricted"
    assert set(body) == {
        "event_id",
        "audience",
        "type",
        "state",
        "title",
        "start_at",
        "end_at",
        "organizer",
        "viewer",
    }
    assert body["viewer"]["join_availability"] == "request"
    assert body["viewer"]["waitlist_position"] == (3 if setup == "waitlisted" else None)
    assert body["viewer"]["participation_status"] == ("pending" if setup == "pending" else None)


def test_a_private_event_is_not_found_for_an_outsider_and_a_guest(
    integration_client: TestClient,
    organizer: AuthenticatedUser,
    viewer: AuthenticatedUser,
    category_id: UUID,
    fakes: Fakes,
) -> None:
    event = _event(organizer, category_id, audience=EventType.PRIVATE)

    _assert_not_found(_get(integration_client, event.id, viewer))
    _assert_not_found(_get(integration_client, event.id))


@pytest.mark.parametrize("state", [EventState.DRAFT, EventState.UNDER_REVIEW, EventState.HIDDEN])
@pytest.mark.parametrize("audience", [EventType.PUBLIC, EventType.PRIVATE])
def test_a_frozen_event_is_not_found_for_everyone_but_its_author(
    integration_client: TestClient,
    organizer: AuthenticatedUser,
    viewer: AuthenticatedUser,
    category_id: UUID,
    fakes: Fakes,
    state: EventState,
    audience: EventType,
) -> None:
    event = _event(organizer, category_id, state=state, audience=audience, ever_published=True)
    fakes.membership.relate(viewer.id, event.id, ViewerRelation.GOING)
    fakes.join_rights.granted.add((event.id, viewer.id))

    _assert_not_found(_get(integration_client, event.id, viewer))
    _assert_not_found(_get(integration_client, event.id))
    own = _get(integration_client, event.id, organizer)
    assert own.status_code == 200
    assert own.json()["audience"] == "organizer"
    assert own.json()["state"] == state.value


def test_an_event_is_not_found_when_its_organizer_blocked_the_viewer_but_not_the_other_way(
    integration_client: TestClient,
    organizer: AuthenticatedUser,
    viewer: AuthenticatedUser,
    category_id: UUID,
    fakes: Fakes,
) -> None:
    event = _event(organizer, category_id)
    fakes.blocks.pairs.add((viewer.id, organizer.id))

    assert _get(integration_client, event.id, viewer).status_code == 200

    fakes.blocks.pairs = {(organizer.id, viewer.id)}

    _assert_not_found(_get(integration_client, event.id, viewer))
    assert _get(integration_client, event.id).status_code == 200


def test_the_not_found_answer_is_the_same_whatever_hides_the_event(
    integration_client: TestClient,
    organizer: AuthenticatedUser,
    viewer: AuthenticatedUser,
    category_id: UUID,
    fakes: Fakes,
) -> None:
    private = _event(organizer, category_id, audience=EventType.PRIVATE)
    hidden = _event(organizer, category_id, state=EventState.HIDDEN)

    answers = [
        _get(integration_client, private.id, viewer).json(),
        _get(integration_client, hidden.id, viewer).json(),
        _get(integration_client, uuid4(), viewer).json(),
    ]

    assert answers[0] == answers[1] == answers[2]


def test_a_deleted_event_is_not_found_even_for_its_author(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(
        organizer,
        category_id,
        state=EventState.DRAFT,
        ever_published=False,
        deleted_at=FACTORY_NOW,
    )

    _assert_not_found(_get(integration_client, event.id, organizer))


def test_a_cancelled_event_shows_the_reason_category_but_never_the_reason_text(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(
        organizer,
        category_id,
        state=EventState.CANCELLED,
        cancel_reason_code=CancelReasonCode.OTHER.value,
        cancel_reason_text="Private details of the organizer",
    )

    body = _get(integration_client, event.id, headers={"Accept-Language": "en"}).json()

    assert body["state"] == "cancelled"
    assert body["cancellation"] == {
        "cancelled_at": body["cancellation"]["cancelled_at"],
        "reason_code": "other",
        "reason_label": "Other reason",
    }
    assert "Private details" not in json.dumps(body)


def test_a_completed_event_stays_readable(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(organizer, category_id, state=EventState.COMPLETED, start_at=_future(-3))

    body = _get(integration_client, event.id).json()

    assert (body["audience"], body["state"]) == ("guest", "completed")


def test_the_organizer_view_has_counts_actions_review_and_moderation_state(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(organizer, category_id, state=EventState.UNDER_REVIEW)
    fakes.membership.counts[event.id] = EventParticipationCounts(event.id, 3, 6, 2, 1, 4, 5)

    response = _get(integration_client, event.id, organizer)

    assert response.status_code == 200
    body = response.json()
    assert body["audience"] == "organizer"
    assert body["participation_counts"] == {
        "confirmed_count": 2,
        "unconfirmed_count": 1,
        "pending_count": 4,
        "waitlist_count": 5,
    }
    assert body["available_actions"] == ["edit", "duplicate", "cancel"]
    assert body["review"]["reasons"] == ["pilot_pre_review"]
    assert body["review"]["due_at"]
    assert body["return_reason"] is None
    assert body["hidden_reason"] is None
    assert body["join_policy_adjusted"] is False
    assert body["cancellation_counts_in_reputation"] is False
    assert body["warnings"] == []
    assert body["first_published_at"] is None
    assert "viewer" not in body
    assert response.headers["Cache-Control"] == "private, no-store"


def test_the_organizer_of_a_published_private_event_gets_the_invitation_link_action(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(organizer, category_id, audience=EventType.PRIVATE)
    fakes.membership.counts[event.id] = EventParticipationCounts(event.id, 2, 7, 1, 1, 0, 0)

    body = _get(integration_client, event.id, organizer).json()

    assert body["available_actions"] == ["edit", "duplicate", "invite_link", "cancel"]
    assert body["cancellation_counts_in_reputation"] is True


def test_a_returned_draft_shows_the_moderator_reason_to_its_author(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(organizer, category_id, state=EventState.DRAFT, ever_published=False)

    body = _get(integration_client, event.id, organizer).json()

    assert body["return_reason"] == "The description needs more detail."
    assert body["available_actions"] == ["edit", "duplicate"]


def test_a_cancelled_event_tells_its_author_who_cancelled_and_if_it_counted(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(organizer, category_id, state=EventState.CANCELLED, cancellation_counted=False)

    body = _get(integration_client, event.id, organizer).json()

    assert body["cancellation"]["cancelled_by"] == "organizer"
    assert body["cancellation"]["counted_in_reputation"] is False
    assert body["cancellation"]["reason_text"] is None
    assert body["cancellation_counts_in_reputation"] is False
    assert body["available_actions"] == ["duplicate"]


def test_the_place_card_shows_the_hours_of_the_event_date_in_almaty(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    place_id = uuid4()
    cover_id = uuid4()
    fakes.media.add(cover_id, alt_text=None)
    fakes.places.places[place_id] = PlaceSummary(
        place_id=place_id,
        city_id=ALMATY_ID,
        district_id=None,
        kind="nature",
        kind_label="Nature · park",
        name="Kok-Zhailau",
        address="Kok-Zhailau",
        lat=43.1,
        lng=77.0,
        cover_media_id=cover_id,
        cover_alt_text="A trail",
        is_archived=False,
    )
    start_at = datetime(2026, 12, 20, 20, 0, tzinfo=UTC)
    event = _event(organizer, category_id, start_at=start_at, location_place_id=place_id)

    place = _get(integration_client, event.id).json()["location"]["place"]

    assert fakes.places.requested_dates == [datetime(2026, 12, 21).date()]
    assert place["name"] == "Kok-Zhailau"
    assert place["hours"] == {
        "date": "2026-12-21",
        "is_closed": False,
        "intervals": [{"opens": "10:00", "closes": "24:00"}],
        "access_note": "Entry by pass",
        "availability": "open",
        "checked_at": "2026-11-20",
    }
    assert place["cover"]["alt_text"] == "A trail"


def test_an_archived_or_unknown_place_gives_no_place_card_but_keeps_the_address(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(organizer, category_id, location_place_id=uuid4())

    location = _get(integration_client, event.id).json()["location"]

    assert location["place"] is None
    assert location["address"]["text"] == "Abay Ave 10, Almaty"


def test_the_district_is_named_when_the_event_has_one(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    district_id = almaty_district_id()
    event = _event(organizer, category_id, district_id=district_id)

    district = _get(integration_client, event.id).json()["location"]["district"]

    assert district["id"] == str(district_id)
    assert district["name"]


def test_photos_follow_the_cover_order_and_only_the_ones_media_shows(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(organizer, category_id, photos=3)
    media_ids = _photo_media_ids(event.id)
    fakes.media.add(media_ids[2])
    fakes.media.add(media_ids[0])

    photos = _get(integration_client, event.id).json()["photos"]

    assert [photo["media_id"] for photo in photos] == [str(media_ids[0]), str(media_ids[2])]
    assert {photo["alt_text"] for photo in photos} == {"A table"}


def _photo_media_ids(event_id: UUID) -> list[UUID]:
    from sqlalchemy import select

    from app.modules.events.infrastructure.persistence.sqlalchemy_models import EventPhotoModel
    from tests.integration_helpers import run_db_operation

    async def operation(session: Any) -> list[UUID]:
        rows = await session.scalars(
            select(EventPhotoModel.media_id)
            .where(EventPhotoModel.event_id == event_id)
            .order_by(EventPhotoModel.position)
        )
        return list(rows)

    return run_db_operation(operation)


def test_the_restriction_label_and_justification_follow_the_language(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(
        organizer,
        category_id,
        restriction_age_min=18,
        restriction_age_max=35,
        restriction_gender="female",
        restriction_justification="comfort_and_trust_in_group",
    )

    ru = _get(integration_client, event.id, headers={"Accept-Language": "ru"}).json()["restriction"]
    en = _get(integration_client, event.id, headers={"Accept-Language": "en"}).json()["restriction"]

    assert ru["label"] == "Только для женщин, 18–35"
    assert ru["justification_text"] == "Комфорт и доверие в группе"
    assert (ru["age_min"], ru["age_max"], ru["gender"]) == (18, 35, "female")
    assert en["label"] == "Women only, 18–35"
    assert en["justification"] == "comfort_and_trust_in_group"


def test_cost_and_attributes_are_informational_fields_of_the_page(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(
        organizer,
        category_id,
        skill_level="beginner",
        equipment="A board game",
        cost_amount_kzt=2000,
        cost_covers="Hall rent",
        cost_how_paid="Cash on site",
    )

    attributes = _get(integration_client, event.id).json()["attributes"]

    assert attributes == {
        "skill_level": "beginner",
        "equipment": "A board game",
        "cost_outside": {"amount_kzt": 2000, "covers": "Hall rent", "how_paid": "Cash on site"},
    }


def test_a_full_event_is_marked_full(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(organizer, category_id, capacity=3)
    fakes.membership.counts[event.id] = EventParticipationCounts(event.id, 2, 0, 0, 0, 0, 0)

    body = _get(integration_client, event.id).json()

    assert (body["joined_count"], body["seats_left"], body["is_full"]) == (2, 0, True)


def test_a_malformed_id_is_a_validation_error_and_a_bad_token_is_refused(
    integration_client: TestClient, organizer: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(organizer, category_id)

    assert integration_client.get("/v1/events/not-a-uuid").status_code == 422
    bad = integration_client.get(
        PATH.format(event.id), headers={"Authorization": "Bearer not-a-token"}
    )
    assert bad.status_code == 401
    wrong_scheme = integration_client.get(
        PATH.format(event.id), headers={"Authorization": "Basic abc"}
    )
    assert wrong_scheme.status_code == 401


def test_the_guest_limit_refuses_the_61st_request_but_never_a_signed_in_user(
    integration_client: TestClient,
    organizer: AuthenticatedUser,
    viewer: AuthenticatedUser,
    category_id: UUID,
    fakes: Fakes,
) -> None:
    event = _event(organizer, category_id)

    guest = [_get(integration_client, event.id).status_code for _ in range(61)]

    assert guest[:60] == [200] * 60
    assert guest[60] == 429
    limited = _get(integration_client, event.id)
    assert_error_response(limited, status=429, error_code="RATE_LIMITED")
    assert limited.json()["details"]["retry_at"]
    assert _get(integration_client, event.id, viewer).status_code == 200


def test_a_suspended_account_is_refused_like_on_any_signed_in_route_and_never_read_as_a_guest(
    integration_client: TestClient,
    integration_settings: Any,
    organizer: AuthenticatedUser,
    category_id: UUID,
    fakes: Fakes,
) -> None:
    event = _event(organizer, category_id)
    suspended = create_authenticated_user(
        integration_client, integration_settings, status=UserStatus.SUSPENDED
    )

    response = _get(integration_client, event.id, suspended)

    assert_error_response(response, status=403, error_code="ACCOUNT_SUSPENDED")
