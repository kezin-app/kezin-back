"""`events_publish_event` and `events_delete_event` through the real app and database
(events.yaml; BRQ-04 S1.4, S1.5, S4.2, S5, A11, R12, AC9; AD-16; Decisions Q-EVENTS-5, 16)."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.common.contracts.text_screening import ScreeningVerdict
from app.modules.events.domain.enums import EventState, EventType
from app.modules.events.infrastructure.persistence.sqlalchemy_models import EventModel
from tests.events.integration.support import (
    CATEGORY_ID,
    CITY_ID,
    DELETED_KEYS,
    PUBLISHED_KEYS,
    REVIEW_REQUESTED_KEYS,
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


def _seed(organizer: AuthenticatedUser, **options: Any) -> UUID:
    async def seed(session: Any) -> UUID:
        start = datetime.now(UTC) + timedelta(days=3)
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


def _publish(client: TestClient, organizer: AuthenticatedUser, event_id: UUID) -> Any:
    return client.post(f"/v1/events/{event_id}/publish", headers=headers_for(organizer))


def _code(response: Any) -> str:
    return str(response.json()["details"]["error_code"])


def test_a_declined_first_draft_is_resubmitted_and_published_directly(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    event_id = _seed(organizer, state=EventState.DRAFT, audience=EventType.PRIVATE)

    response = _publish(integration_client, organizer, event_id)

    assert response.status_code == 200, response.text
    assert response.json()["outcome"] == "published"
    row = _row(event_id)
    assert (row.state, row.return_reason, row.first_published_at is not None) == (
        "published",
        None,
        True,
    )
    assert [t[1:] for t in transitions(str(event_id))] == [
        ("draft", "organizer"),
        ("published", "organizer"),
    ]
    (name, payload), *_ = outbox_rows(str(event_id))
    assert (name, set(payload)) == ("events.event.published", PUBLISHED_KEYS)
    assert (payload["via"], payload["is_resume"]) == ("direct", False)


def test_an_ever_published_draft_resumes_as_resubmitted(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    event_id = _seed(
        organizer, state=EventState.DRAFT, audience=EventType.PRIVATE, ever_published=True
    )

    response = _publish(integration_client, organizer, event_id)

    assert response.status_code == 200, response.text
    ((_, payload),) = outbox_rows(str(event_id))
    assert (payload["via"], payload["is_resume"]) == ("resubmitted", True)


def test_a_returned_public_draft_goes_back_to_review_with_a_new_round(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    event_id = _seed(
        organizer, state=EventState.DRAFT, audience=EventType.PUBLIC, ever_published=True
    )

    response = _publish(integration_client, organizer, event_id)

    assert response.status_code == 200, response.text
    assert response.json()["outcome"] == "under_review"
    ((name, payload),) = outbox_rows(str(event_id))
    assert name == "events.event.review_requested"
    assert set(payload) == REVIEW_REQUESTED_KEYS
    assert (payload["is_resume"], payload["review_round"], payload["reasons"]) == (
        True,
        1,
        ["pilot"],
    )
    assert _row(event_id).review_round == 1


def test_a_resume_after_the_start_is_refused_and_the_event_stays_frozen(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    started = datetime.now(UTC) - timedelta(hours=1)
    event_id = _seed(
        organizer,
        state=EventState.DRAFT,
        audience=EventType.PRIVATE,
        ever_published=True,
        start_at=started,
        end_at=started + timedelta(hours=3),
    )

    response = _publish(integration_client, organizer, event_id)

    assert (response.status_code, _code(response)) == (409, "EVENT_ALREADY_STARTED")
    assert _row(event_id).state == "draft"
    assert outbox_rows(str(event_id)) == []


def test_resubmitting_screens_the_stored_text(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    owners.screening.verdict = ScreeningVerdict.CLEAR
    organizer = new_user(integration_client, integration_settings)
    event_id = _seed(organizer, state=EventState.DRAFT, audience=EventType.PRIVATE)

    response = _publish(integration_client, organizer, event_id)

    assert (response.status_code, _code(response)) == (422, "EVENT_CONTENT_PROHIBITED")
    assert _row(event_id).state == "draft"


def test_only_the_organizer_publishes_and_only_a_draft(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    stranger = new_user(integration_client, integration_settings)
    draft = _seed(organizer, state=EventState.DRAFT, audience=EventType.PRIVATE)
    live = _seed(organizer, state=EventState.PUBLISHED)

    assert _code(_publish(integration_client, stranger, draft)) == "EVENT_ACTION_FORBIDDEN"
    refused = _publish(integration_client, organizer, live)
    assert (refused.status_code, _code(refused)) == (409, "EVENT_NOT_PUBLISHABLE")


def test_a_never_published_draft_is_deleted_softly_and_announced(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    event_id = _seed(organizer, state=EventState.DRAFT)

    response = integration_client.delete(f"/v1/events/{event_id}", headers=headers_for(organizer))

    assert response.status_code == 200, response.text
    assert _row(event_id).deleted_at is not None
    ((name, payload),) = outbox_rows(str(event_id))
    assert (name, set(payload)) == ("events.event.deleted", DELETED_KEYS)
    assert _code(_publish(integration_client, organizer, event_id)) == "EVENT_NOT_FOUND"


def test_an_ever_published_event_is_never_deleted_and_other_states_are_not_deletable(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    stranger = new_user(integration_client, integration_settings)
    headers = headers_for(organizer)
    returned = _seed(organizer, state=EventState.DRAFT, ever_published=True)
    in_review = _seed(organizer, state=EventState.UNDER_REVIEW, ever_published=False)

    frozen = integration_client.delete(f"/v1/events/{returned}", headers=headers)
    reviewing = integration_client.delete(f"/v1/events/{in_review}", headers=headers)
    foreign = integration_client.delete(f"/v1/events/{returned}", headers=headers_for(stranger))

    assert (frozen.status_code, _code(frozen)) == (409, "EVENT_DELETE_NOT_ALLOWED")
    assert (reviewing.status_code, _code(reviewing)) == (409, "EVENT_NOT_DELETABLE")
    assert _code(foreign) == "EVENT_ACTION_FORBIDDEN"
    assert _row(returned).deleted_at is None
