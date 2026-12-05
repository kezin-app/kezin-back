"""The staff event lookup and event card against the stack (events.admin.yaml; BRQ-13 S1 step 3,
S3, S7 step 1, R3, R4, R7, A1; BRQ-04 S4, 4.6). The audit port is the real audits service."""

from collections.abc import Generator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditAccessEntryModel
from app.modules.events.domain.enums import EventState, EventType
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.events.integration.support import CATEGORY_ID, CITY_ID, Owners
from tests.factories.events import make_change, seed_event
from tests.integration_helpers import SEED_CITY_ID, auth_headers, run_db_operation

pytestmark = pytest.mark.integration

EVENTS = "/v1/admin/events"


@pytest.fixture
def client(integration_client: TestClient) -> Generator[TestClient]:
    owners = Owners(integration_client)
    yield integration_client
    owners.remove()


def _headers(client: TestClient, role: str = "support") -> dict[str, str]:
    response = Staff(role).sign_in(client)
    assert response.status_code == 200
    return auth_headers(response.json()["access_token"])


def _organizer() -> UUID:
    user_id = uuid4()

    async def command(session: Any) -> None:
        session.add(
            UserModel(
                id=user_id,
                role="user",
                status="active",
                display_name="Aigerim",
                date_of_birth=date(1995, 4, 2),
                city_id=SEED_CITY_ID,
                authorization_version=1,
                created_at=datetime.now(UTC),
            )
        )
        await session.commit()

    run_db_operation(command)
    return user_id


def _event(organizer_id: UUID, **options: Any) -> UUID:
    async def command(session: Any) -> UUID:
        event = await seed_event(
            session, organizer_id=organizer_id, category_id=CATEGORY_ID, city_id=CITY_ID, **options
        )
        session.add(make_change(event.id))
        await session.commit()
        return event.id

    return run_db_operation(command)


def _access_entries(object_id: UUID) -> list[AuditAccessEntryModel]:
    async def read(session: Any) -> list[AuditAccessEntryModel]:
        statement = select(AuditAccessEntryModel).where(
            AuditAccessEntryModel.object_id == object_id
        )
        return list((await session.execute(statement)).scalars())

    return run_db_operation(read)


def _ids(response: Any) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["event_id"] for item in response.json()["items"]]


def test_the_lookup_matches_the_contract_and_filters_by_id_title_organizer_and_state(
    client: TestClient,
) -> None:
    headers = _headers(client)
    organizer = _organizer()
    soon = datetime.now(UTC) + timedelta(days=2)
    public = _event(organizer, title="Morning run in the park", start_at=soon)
    private = _event(
        organizer,
        title="Private dinner club",
        audience=EventType.PRIVATE,
        state=EventState.UNDER_REVIEW,
        ever_published=False,
        start_at=soon + timedelta(days=1),
    )

    everything = client.get(EVENTS, headers=headers, params={"organizer_id": str(organizer)})
    assert_matches_contract_schema(everything.json(), "AdminEventPageResponse")
    assert _ids(everything) == [str(private), str(public)]
    assert everything.json()["pagination"]["total_items"] == 2

    by_id = client.get(EVENTS, headers=headers, params={"q": str(public)})
    by_title = client.get(
        EVENTS, headers=headers, params={"q": "dinner", "organizer_id": str(organizer)}
    )
    by_state = client.get(
        EVENTS,
        headers=headers,
        params={"organizer_id": str(organizer), "state": "under_review", "sort_key": "created_at"},
    )
    assert _ids(by_id) == [str(public)]
    assert _ids(by_title) == [str(private)]
    assert _ids(by_state) == [str(private)]


def test_an_unknown_sort_key_is_refused(client: TestClient) -> None:
    response = client.get(EVENTS, headers=_headers(client), params={"sort_key": "title"})

    assert_error_response(response, status=422, error_code="INVALID_SORT_KEY")


def test_the_card_shows_every_field_and_logs_the_access(client: TestClient) -> None:
    headers = _headers(client, "moderator")
    organizer = _organizer()
    event_id = _event(
        organizer,
        audience=EventType.PRIVATE,
        start_at=datetime.now(UTC) + timedelta(days=2),
    )

    response = client.get(f"{EVENTS}/{event_id}", headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminEventResponse")
    assert (body["event_id"], body["type"], body["state"]) == (
        str(event_id),
        "private",
        "published",
    )
    assert body["organizer"]["user_id"] == str(organizer)
    assert body["review"]["review_case_id"] is None
    assert [item["to_state"] for item in body["transitions"]] == ["published"]
    assert len(body["changes"]) == 1
    entries = _access_entries(event_id)
    assert [(entry.access_kind, entry.object_type) for entry in entries] == [
        ("event_view", "event")
    ]


def test_an_unknown_event_is_not_found_and_the_look_is_still_logged(client: TestClient) -> None:
    event_id = uuid4()

    response = client.get(f"{EVENTS}/{event_id}", headers=_headers(client))

    assert_error_response(response, status=404, error_code="EVENT_NOT_FOUND")
    assert len(_access_entries(event_id)) == 1
