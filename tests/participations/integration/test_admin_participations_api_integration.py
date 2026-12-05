"""`admin_participations_list_participations` through the real app, the migrated tables and the real
audits service (story 15-12; participations.admin.yaml; BRQ-13 S3 step 2, R6, R7; BRQ-05 4.7):
participations and Waitlist entries of one user with the staff-only flags, the `kind` filter, both
sort keys, the access entry and the refusals."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditAccessEntryModel
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    AttendanceConfirmationModel,
    ParticipationEventCounterModel,
    ParticipationModel,
    WaitlistEntryModel,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.events.integration.support import CATEGORY_ID, CITY_ID
from tests.factories.events import seed_event
from tests.integration_helpers import SEED_CITY_ID, auth_headers, run_db_operation

pytestmark = pytest.mark.integration

LIST = "/v1/admin/participations"
NOW = datetime.now(UTC).replace(microsecond=0)


@dataclass(frozen=True)
class _World:
    user_id: UUID
    early_event: UUID  # starts first
    late_event: UUID
    going: UUID  # early event, confirmed, created first
    left_late: UUID  # late event, left late after an Organizer block
    restricted: UUID  # late event, pending via the reliability restriction
    waiting: UUID  # early event, waiting
    left_entry: UUID  # late event, left the Waitlist


def _headers(client: TestClient, role: str) -> dict[str, str]:
    response = Staff(role).sign_in(client)
    assert response.status_code == 200
    return auth_headers(response.json()["access_token"])


def _seed_world() -> _World:
    user_id = uuid4()
    organizer_id = uuid4()
    ids = {name: uuid4() for name in ("going", "left_late", "restricted", "waiting", "left_entry")}

    async def command(session: Any) -> tuple[UUID, UUID]:
        session.add(
            UserModel(
                id=organizer_id,
                role="user",
                status="active",
                display_name="Aigerim",
                date_of_birth=date(1995, 4, 2),
                city_id=SEED_CITY_ID,
                authorization_version=1,
                created_at=NOW,
            )
        )
        await session.flush()
        events = []
        for days, title in ((1, "Morning run in the park"), (3, "Evening board games")):
            start_at = NOW + timedelta(days=days)
            event = await seed_event(
                session,
                organizer_id=organizer_id,
                category_id=CATEGORY_ID,
                city_id=CITY_ID,
                title=title,
                start_at=start_at,
            )
            session.add(
                ParticipationEventCounterModel(
                    event_id=event.id,
                    organizer_id=organizer_id,
                    capacity=10,
                    start_at=start_at,
                    end_at=start_at + timedelta(hours=3),
                )
            )
            events.append(event.id)
        early, late = events
        await session.flush()
        session.add_all(
            [
                ParticipationModel(
                    id=ids["going"],
                    event_id=early,
                    user_id=user_id,
                    status="going",
                    join_path="open",
                    joined_at=NOW - timedelta(hours=5),
                    created_at=NOW - timedelta(hours=5),
                ),
                ParticipationModel(
                    id=ids["left_late"],
                    event_id=late,
                    user_id=user_id,
                    status="left",
                    join_path="open",
                    joined_at=NOW - timedelta(hours=4),
                    left_at=NOW - timedelta(hours=3),
                    end_reason="blocked",
                    late_withdrawal=True,
                    created_at=NOW - timedelta(hours=4),
                ),
                ParticipationModel(
                    id=ids["restricted"],
                    event_id=late,
                    user_id=user_id,
                    status="pending",
                    join_path="approval",
                    via_reliability_restriction=True,
                    requested_at=NOW - timedelta(hours=2),
                    created_at=NOW - timedelta(hours=2),
                ),
                WaitlistEntryModel(
                    id=ids["waiting"],
                    event_id=early,
                    user_id=user_id,
                    created_at=NOW - timedelta(hours=1),
                ),
                WaitlistEntryModel(
                    id=ids["left_entry"],
                    event_id=late,
                    user_id=user_id,
                    status="left",
                    ended_at=NOW - timedelta(minutes=30),
                    created_at=NOW - timedelta(minutes=45),
                ),
                ParticipationModel(  # another user's row never shows
                    event_id=early, user_id=uuid4(), status="going", join_path="open"
                ),
            ]
        )
        await session.flush()
        session.add(
            AttendanceConfirmationModel(
                participation_id=ids["going"],
                event_id=early,
                user_id=user_id,
                status="confirmed",
                source="user",
                confirmed_at=NOW - timedelta(minutes=10),
            )
        )
        await session.commit()
        return early, late

    early, late = run_db_operation(command)
    return _World(user_id=user_id, early_event=early, late_event=late, **ids)


def _access_entries(object_id: UUID) -> list[AuditAccessEntryModel]:
    async def read(session: Any) -> list[AuditAccessEntryModel]:
        statement = select(AuditAccessEntryModel).where(
            AuditAccessEntryModel.object_id == object_id
        )
        return list((await session.execute(statement)).scalars())

    return run_db_operation(read)


def _ids(response: Any) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()["items"]]


def test_the_list_carries_participations_and_waitlist_entries_with_the_staff_only_flags(
    integration_client: TestClient,
) -> None:
    world = _seed_world()

    response = integration_client.get(
        LIST,
        headers=_headers(integration_client, "support"),
        params={"user_id": str(world.user_id)},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminParticipationPageResponse")
    assert body["pagination"]["total_items"] == 5
    items = {item["id"]: item for item in body["items"]}
    assert list(items) == [
        str(world.left_entry),
        str(world.waiting),
        str(world.restricted),
        str(world.left_late),
        str(world.going),
    ]
    going = items[str(world.going)]
    assert (going["kind"], going["status"], going["confirmed"]) == ("participation", "going", True)
    assert going["event"]["event_id"] == str(world.early_event)
    assert going["event"]["title"] == "Morning run in the park"
    left = items[str(world.left_late)]
    assert (left["late_withdrawal"], left["end_reason"], left["confirmed"]) == (
        True,
        "released",
        False,
    )
    restricted = items[str(world.restricted)]
    assert (restricted["status"], restricted["via_reliability_restriction"]) == ("pending", True)
    assert restricted["confirmed"] is None
    waiting = items[str(world.waiting)]
    assert waiting["kind"] == "waitlist_entry"
    assert (waiting["status"], waiting["join_path"], waiting["confirmed"], waiting["left_at"]) == (
        "waiting",
        None,
        None,
        None,
    )
    assert items[str(world.left_entry)]["left_at"] is not None


def test_every_access_is_recorded_as_a_profile_view_of_the_user(
    integration_client: TestClient,
) -> None:
    world = _seed_world()
    headers = _headers(integration_client, "moderator")

    for _ in range(2):
        response = integration_client.get(
            LIST, headers=headers, params={"user_id": str(world.user_id)}
        )
        assert response.status_code == 200, response.text

    entries = _access_entries(world.user_id)
    assert [(entry.access_kind, entry.object_type) for entry in entries] == [
        ("profile_view", "user"),
        ("profile_view", "user"),
    ]
    assert entries[0].details == {"section": "participations"}


def test_the_kind_filter_and_the_event_start_sort(integration_client: TestClient) -> None:
    world = _seed_world()
    headers = _headers(integration_client, "admin")
    user = {"user_id": str(world.user_id)}

    waitlist = integration_client.get(
        LIST, headers=headers, params={**user, "kind": "waitlist_entry"}
    )
    participations = integration_client.get(
        LIST, headers=headers, params={**user, "kind": "participation", "sorting_method": "asc"}
    )
    by_start = integration_client.get(
        LIST,
        headers=headers,
        params={**user, "sort_key": "event_start_at", "sorting_method": "asc", "limit": 2},
    )

    assert _ids(waitlist) == [str(world.left_entry), str(world.waiting)]
    assert _ids(participations) == [str(world.going), str(world.left_late), str(world.restricted)]
    assert waitlist.json()["pagination"]["total_items"] == 2
    assert participations.json()["pagination"]["total_items"] == 3
    assert _ids(by_start) == [str(world.going), str(world.waiting)]
    assert by_start.json()["pagination"]["total_items"] == 5


def test_an_unknown_user_is_an_empty_page_and_the_access_is_still_recorded(
    integration_client: TestClient,
) -> None:
    user_id = uuid4()
    response = integration_client.get(
        LIST, headers=_headers(integration_client, "super_admin"), params={"user_id": str(user_id)}
    )

    assert response.status_code == 200, response.text
    assert response.json()["items"] == []
    assert response.json()["pagination"]["total_items"] == 0
    assert [entry.access_kind for entry in _access_entries(user_id)] == ["profile_view"]


@pytest.mark.parametrize("params", [{}, {"user_id": "not-a-uuid"}, {"kind": "event"}])
def test_a_missing_user_or_an_unknown_kind_is_unprocessable(
    integration_client: TestClient, params: dict[str, str]
) -> None:
    query = {"user_id": str(uuid4()), **params} if "kind" in params else params

    response = integration_client.get(
        LIST, headers=_headers(integration_client, "support"), params=query
    )

    assert response.status_code == 422, response.text


def test_an_unknown_sort_key_is_refused_without_an_access_entry(
    integration_client: TestClient,
) -> None:
    user_id = uuid4()

    response = integration_client.get(
        LIST,
        headers=_headers(integration_client, "support"),
        params={"user_id": str(user_id), "sort_key": "title"},
    )

    assert_error_response(response, status=422, error_code="INVALID_SORT_KEY")
    assert _access_entries(user_id) == []


def test_a_caller_without_staff_credentials_is_refused(integration_client: TestClient) -> None:
    response = integration_client.get(LIST, params={"user_id": str(uuid4())})

    assert response.status_code == 401
