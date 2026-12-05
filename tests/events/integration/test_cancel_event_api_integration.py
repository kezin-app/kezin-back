"""`events_cancel_event` through the real app and database (events.yaml; BRQ-04 S3, S8, R9, R15,
A6, A10, AC7, AC8; BRQ-05 A7, A10; BRQ-12 A2)."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.modules.events.domain.enums import EventState
from app.modules.events.infrastructure.persistence.sqlalchemy_models import EventModel
from tests.events.integration.support import (
    CANCELLED_KEYS,
    CATEGORY_ID,
    CITY_ID,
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


def _cancel(
    client: TestClient,
    organizer: AuthenticatedUser,
    event_id: UUID,
    code: str = "venue_unavailable",
    text: str | None = None,
) -> Any:
    return client.post(
        f"/v1/events/{event_id}/cancel",
        json={"reason_code": code, "reason_text": text},
        headers=headers_for(organizer),
    )


def _code(response: Any) -> str:
    return str(response.json()["details"]["error_code"])


def test_cancelling_a_published_event_freezes_joining_and_carries_the_audience(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    event_id = _seed(organizer, state=EventState.PUBLISHED)
    owners.membership.joined = 2
    owners.terms.joined = (uuid4(), uuid4())
    owners.terms.waitlisted = (uuid4(),)

    response = _cancel(integration_client, organizer, event_id)

    assert response.status_code == 200, response.text
    assert response.json()["counted_in_reputation"] is True
    assert response.json()["event"]["state"] == "cancelled"
    row = _row(event_id)
    assert (row.state, row.cancel_reason_code, row.cancelled_by, row.cancellation_counted) == (
        "cancelled",
        "venue_unavailable",
        "organizer",
        True,
    )
    assert owners.terms.joinable_calls == [(False, "cancelled")]
    assert transitions(str(event_id))[-1][:2] == ("published", "cancelled")
    ((name, payload),) = outbox_rows(str(event_id))
    assert (name, set(payload)) == ("events.event.cancelled", CANCELLED_KEYS)
    assert payload["previous_state"] == "published"
    assert payload["joined_user_ids"] == [str(user) for user in owners.terms.joined]
    assert payload["waitlisted_user_ids"] == [str(user) for user in owners.terms.waitlisted]
    assert payload["counted_in_reputation"] is True


def test_a_cancellation_from_review_or_with_nobody_joined_is_not_counted(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    in_review = _seed(organizer, state=EventState.UNDER_REVIEW, ever_published=False)
    empty = _seed(organizer, state=EventState.PUBLISHED)
    owners.membership.joined = 3
    reviewed = _cancel(integration_client, organizer, in_review)
    owners.membership.joined = 0
    unjoined = _cancel(integration_client, organizer, empty)

    assert reviewed.json()["counted_in_reputation"] is False
    assert unjoined.json()["counted_in_reputation"] is False
    assert _row(empty).cancellation_counted is False
    assert dict(outbox_rows(str(in_review)))["events.event.cancelled"]["previous_state"] == (
        "under_review"
    )


def test_an_ever_published_returned_draft_can_be_cancelled(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    event_id = _seed(organizer, state=EventState.DRAFT, ever_published=True)

    response = _cancel(integration_client, organizer, event_id)

    assert response.status_code == 200, response.text
    assert dict(outbox_rows(str(event_id)))["events.event.cancelled"]["previous_state"] == "draft"


def test_other_needs_a_reason_text_and_the_text_is_kept(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    event_id = _seed(organizer, state=EventState.PUBLISHED)

    missing = _cancel(integration_client, organizer, event_id, "other", "   ")
    given = _cancel(integration_client, organizer, event_id, "other", "  Burst pipe  ")

    assert (missing.status_code, _code(missing)) == (422, "EVENT_CANCEL_REASON_REQUIRED")
    assert given.status_code == 200, given.text
    assert _row(event_id).cancel_reason_text == "Burst pipe"


def test_only_the_organizer_cancels_and_only_a_live_unfinished_event(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    stranger = new_user(integration_client, integration_settings)
    live = _seed(organizer, state=EventState.PUBLISHED)
    done = _seed(organizer, state=EventState.COMPLETED)
    never_published_draft = _seed(organizer, state=EventState.DRAFT)
    ended = _seed(organizer, hours_to_start=-5, state=EventState.PUBLISHED)

    assert _code(_cancel(integration_client, stranger, live)) == "EVENT_ACTION_FORBIDDEN"
    for event_id in (done, never_published_draft, ended):
        refused = _cancel(integration_client, organizer, event_id)
        assert (refused.status_code, _code(refused)) == (409, "EVENT_NOT_CANCELLABLE")
    assert _code(_cancel(integration_client, organizer, uuid4())) == "EVENT_NOT_FOUND"
