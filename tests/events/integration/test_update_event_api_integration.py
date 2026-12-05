"""`events_update_event` through the real app and database (events.yaml; BRQ-04 S2, S5.1, R2-R8,
A8, A9, A16, A19, AC5, AC6; BRQ-05 A8, R6)."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.common.contracts.text_screening import ScreeningVerdict
from app.modules.events.domain.enums import EventState, EventType
from app.modules.events.infrastructure.persistence.sqlalchemy_models import (
    EventChangeModel,
    EventModel,
    EventPhotoModel,
)
from tests.events.integration.support import (
    CATEGORY_ID,
    CHANGED_KEYS,
    CITY_ID,
    HIDDEN_KEYS,
    Owners,
    outbox_rows,
    transitions,
)
from tests.factories.events import seed_event
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import AuthenticatedUser, run_db_operation

pytestmark = pytest.mark.integration


@pytest.fixture
def owners(integration_client: TestClient) -> Iterator[Owners]:
    fakes = Owners(integration_client)
    yield fakes
    fakes.remove()


def _seed(organizer: AuthenticatedUser, hours_to_start: float = 72, **options: Any) -> UUID:
    async def seed(session: Any) -> UUID:
        start = datetime.now(UTC) + timedelta(hours=hours_to_start)
        options.setdefault("category_id", CATEGORY_ID)
        options.setdefault("city_id", CITY_ID)
        options.setdefault("start_at", start)
        options.setdefault("end_at", options["start_at"] + timedelta(hours=3))
        event = await seed_event(session, organizer_id=organizer.id, **options)
        await session.commit()
        return event.id

    return run_db_operation(seed)


def _row(event_id: UUID) -> EventModel:
    async def read(session: Any) -> EventModel:
        row = (
            await session.execute(select(EventModel).where(EventModel.id == event_id))
        ).scalar_one()
        session.expunge(row)
        return row

    return run_db_operation(read)


def _changes(event_id: UUID) -> list[EventChangeModel]:
    async def read(session: Any) -> list[EventChangeModel]:
        rows = (
            (
                await session.execute(
                    select(EventChangeModel).where(EventChangeModel.event_id == event_id)
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            session.expunge(row)
        return list(rows)

    return run_db_operation(read)


def _patch(
    client: TestClient, organizer: AuthenticatedUser, event_id: UUID, body: dict[str, Any]
) -> Any:
    return client.patch(f"/v1/events/{event_id}", json=body, headers=headers_for(organizer))


def _code(response: Any) -> str:
    return str(response.json()["details"]["error_code"])


def test_moving_a_published_event_records_the_change_and_announces_it(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    event_id = _seed(organizer, state=EventState.PUBLISHED, audience=EventType.PUBLIC)
    owners.membership.joined = owners.membership.confirmed = 2
    new_start = datetime.now(UTC) + timedelta(days=5)

    response = _patch(
        integration_client,
        organizer,
        event_id,
        {
            "start_at": new_start.isoformat(),
            "end_at": (new_start + timedelta(hours=2)).isoformat(),
            "title": "Evening board games v2",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["outcome"], body["participants_notified"]) == ("saved", True)
    assert body["event"]["title"] == "Evening board games v2"
    (change,) = _changes(event_id)
    assert set(change.changed_fields) == {"start_at", "end_at"}
    assert (change.within_two_hours_of_start, change.confirmed_count_at_change) == (False, 2)
    ((name, payload),) = outbox_rows(str(event_id))
    assert (name, set(payload)) == ("events.event.changed", CHANGED_KEYS)
    assert payload["schedule_or_place_changed"] is True
    assert set(payload["changed_fields"]) == {"title", "start_at", "end_at"}
    assert payload["old"]["start_at"] != payload["new"]["start_at"]
    assert _row(event_id).title == "Evening board games v2"


def test_a_text_only_edit_is_not_a_schedule_change_and_a_near_start_move_is_tracked(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    plain = _seed(organizer, state=EventState.PUBLISHED)
    near = _seed(organizer, hours_to_start=1.5, state=EventState.PUBLISHED)

    text = _patch(
        integration_client,
        organizer,
        plain,
        {"description": "A different description that is long enough."},
    )
    moved = _patch(
        integration_client,
        organizer,
        near,
        {
            "meeting_point": {
                "address": {"text": "Gate 3", "point": {"lat": 43.2, "lng": 76.9}},
                "note": None,
            }
        },
    )

    assert text.status_code == moved.status_code == 200, (text.text, moved.text)
    assert text.json()["participants_notified"] is False
    assert _changes(plain) == []
    ((_, payload),) = outbox_rows(str(plain))
    assert payload["schedule_or_place_changed"] is False
    (change,) = _changes(near)
    assert (change.changed_fields, change.within_two_hours_of_start) == (["meeting_point"], True)


def test_the_capacity_cannot_go_below_the_joined_count_and_a_restriction_cannot_tighten(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    event_id = _seed(
        organizer,
        state=EventState.PUBLISHED,
        capacity=10,
        restriction_age_min=25,
        restriction_justification="age_appropriate_activity",
    )
    owners.membership.joined = 4
    restriction = {
        "age_min": 30,
        "age_max": None,
        "gender": None,
        "justification": "age_appropriate_activity",
    }

    capacity = _patch(integration_client, organizer, event_id, {"capacity": 4})
    tightened = _patch(integration_client, organizer, event_id, {"restriction": restriction})
    loosened = _patch(
        integration_client, organizer, event_id, {"restriction": {**restriction, "age_min": 20}}
    )
    fits = _patch(integration_client, organizer, event_id, {"capacity": 5})

    assert (capacity.status_code, _code(capacity)) == (409, "EVENT_CAPACITY_BELOW_PARTICIPANTS")
    assert capacity.json()["details"]["joined_count"] == 4
    assert (tightened.status_code, _code(tightened)) == (409, "EVENT_RESTRICTION_AFTER_JOIN")
    assert loosened.status_code == fits.status_code == 200, (loosened.text, fits.text)
    row = _row(event_id)
    assert (row.capacity, row.restriction_age_min) == (5, 20)


def test_a_clear_match_refuses_and_a_new_match_hides_a_published_event(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    live = _seed(organizer, state=EventState.PUBLISHED)
    returned = _seed(organizer, state=EventState.DRAFT)
    edit = {"title": "A freshly edited title"}

    owners.screening.verdict = ScreeningVerdict.CLEAR
    refused = _patch(integration_client, organizer, live, edit)
    owners.screening.verdict = ScreeningVerdict.AMBIGUOUS
    hidden = _patch(integration_client, organizer, live, edit)
    draft = _patch(integration_client, organizer, returned, edit)

    assert (refused.status_code, _code(refused)) == (422, "EVENT_CONTENT_PROHIBITED")
    assert hidden.status_code == 200, hidden.text
    assert hidden.json()["outcome"] == "hidden_pending_review"
    row = _row(live)
    assert (row.state, row.title) == ("hidden", "A freshly edited title")
    assert row.hidden_reason
    assert [name for name, _ in outbox_rows(str(live))] == [
        "events.event.changed",
        "events.event.hidden",
    ]
    payload = dict(outbox_rows(str(live)))["events.event.hidden"]
    assert set(payload) == HIDDEN_KEYS
    assert (payload["reason_kind"], len(payload["matched_stop_word_ids"])) == ("stop_word_match", 1)
    assert transitions(str(live))[-1][:2] == ("published", "hidden")
    assert (draft.status_code, draft.json()["outcome"]) == (200, "saved")
    assert _row(returned).state == "draft"


def test_photos_are_replaced_with_claims_for_new_files_and_releases_for_dropped_ones(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    kept, dropped, added = uuid4(), uuid4(), uuid4()

    async def seed(session: Any) -> UUID:
        from tests.factories.events import make_photo

        event = await seed_event(
            session,
            organizer_id=organizer.id,
            category_id=CATEGORY_ID,
            city_id=CITY_ID,
            state=EventState.PUBLISHED,
            start_at=datetime.now(UTC) + timedelta(days=3),
            end_at=datetime.now(UTC) + timedelta(days=3, hours=3),
        )
        session.add(make_photo(event.id, 0, media_id=kept))
        session.add(make_photo(event.id, 1, media_id=dropped))
        await session.commit()
        return event.id

    event_id = run_db_operation(seed)

    response = _patch(
        integration_client,
        organizer,
        event_id,
        {
            "photos": [
                {"media_id": str(added), "alt_text": "New table"},
                {"media_id": str(kept), "alt_text": "A table"},
            ]
        },
    )

    assert response.status_code == 200, response.text
    assert (owners.media.attached, owners.media.released) == ([added], [dropped])

    async def rows(session: Any) -> list[tuple[UUID, int]]:
        found = await session.execute(
            select(EventPhotoModel).where(EventPhotoModel.event_id == event_id)
        )
        return sorted((row.media_id, row.position) for row in found.scalars())

    assert run_db_operation(rows) == sorted([(added, 0), (kept, 1)], key=lambda item: item)


def test_only_the_organizer_edits_and_only_before_the_start_in_an_editable_state(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    stranger = new_user(integration_client, integration_settings)
    live = _seed(organizer, state=EventState.PUBLISHED)
    cancelled = _seed(organizer, state=EventState.CANCELLED)
    started = _seed(organizer, hours_to_start=-1, state=EventState.PUBLISHED)
    edit = {"title": "Another title here"}

    assert _code(_patch(integration_client, stranger, live, edit)) == "EVENT_ACTION_FORBIDDEN"
    assert _code(_patch(integration_client, organizer, cancelled, edit)) == "EVENT_NOT_EDITABLE"
    assert _code(_patch(integration_client, organizer, started, edit)) == "EVENT_ALREADY_STARTED"
    assert _code(_patch(integration_client, organizer, uuid4(), edit)) == "EVENT_NOT_FOUND"
