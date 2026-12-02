"""`events_create_event` through the real app and database (events.yaml; BRQ-04 S1, S4.1, S5,
R1-R7, R10, A5, A12, A14, AC1-AC4, AC9-AC11). The catalog, eligibility and screening owners are
replaced; everything events owns is real."""

from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.eligibility import OrganizerEligibility
from app.common.contracts.text_screening import (
    ScreenedText,
    ScreeningResult,
    ScreeningVerdict,
    StopWordMatch,
)
from app.core.dependencies import (
    get_app_config_reader,
    get_catalog_reader,
    get_organizer_eligibility_reader,
    get_text_screening_service,
)
from app.core.outbox.models import OutboxEventModel
from app.modules.events.infrastructure.persistence.sqlalchemy_models import (
    EventModel,
    EventStateTransitionModel,
)
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import run_db_operation

pytestmark = pytest.mark.integration

CATEGORY_ID = uuid4()
CITY_ID = uuid4()

# `_events.md` payload keys.
PUBLISHED_KEYS = {
    "event_id", "organizer_id", "type", "occurred_at", "title", "category_id", "city_id",
    "start_at", "end_at", "capacity", "published_at", "via", "is_resume", "review_round",
    "post_review_flagged",
}  # fmt: skip
REVIEW_REQUESTED_KEYS = {
    "event_id", "organizer_id", "type", "occurred_at", "title", "reasons", "review_round",
    "is_resume", "requested_at", "target_due_at", "due_at", "always_review",
}  # fmt: skip


class FakeCatalogs:
    """Categories are empty in the seed until the catalogs epic (Q-E14-1)."""

    async def get_categories(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return {CATEGORY_ID: CatalogItemValue(CATEGORY_ID, "Board games", "board-games", True)}

    async def get_cities(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return {CITY_ID: CatalogItemValue(CITY_ID, "Almaty", "almaty", True)}

    async def get_districts(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return {}

    async def get_default_city_id(self) -> UUID:
        return CITY_ID

    async def get_city_bbox(self, city_id: UUID) -> tuple[float, float, float, float] | None:
        return None

    async def get_district_center(self, district_id: UUID) -> tuple[float, float] | None:
        return None

    async def resolve_district(self, city_id: UUID, lat: float, lng: float) -> UUID | None:
        return None


class FakeEligibility:
    def __init__(self, *, phone_verified: bool = True, acknowledged: bool = True) -> None:
        self._status = OrganizerEligibility("active", phone_verified, acknowledged)

    async def get_eligibility(self, user_id: UUID) -> OrganizerEligibility:
        return self._status


class FakeScreening:
    def __init__(self, verdict: ScreeningVerdict = ScreeningVerdict.PASS) -> None:
        self.verdict = verdict

    async def screen(self, texts: Sequence[ScreenedText]) -> ScreeningResult:
        matches = (
            ()
            if self.verdict is ScreeningVerdict.PASS
            else (StopWordMatch("title", uuid4(), "term", "en", "clear"),)
        )
        return ScreeningResult(self.verdict, matches, "P19")


class FakeAppConfig:
    """The truncated test database holds no seeded parameter; the pilot flag is on."""

    async def get_bool(self, key: str) -> bool:
        return True

    async def get_int(self, key: str) -> int:
        raise AssertionError(key)


class Owners:
    def __init__(self, client: TestClient) -> None:
        self._overrides = client.app.dependency_overrides  # type: ignore[attr-defined]
        self.eligibility = FakeEligibility()
        self.screening = FakeScreening()
        self._overrides[get_catalog_reader] = lambda: FakeCatalogs()
        self._overrides[get_app_config_reader] = lambda: FakeAppConfig()
        self._overrides[get_organizer_eligibility_reader] = lambda: self.eligibility
        self._overrides[get_text_screening_service] = lambda: self.screening

    def remove(self) -> None:
        for dependency in (
            get_app_config_reader,
            get_catalog_reader,
            get_organizer_eligibility_reader,
            get_text_screening_service,
        ):
            self._overrides.pop(dependency, None)


@pytest.fixture
def owners(integration_client: TestClient) -> Iterator[Owners]:
    fakes = Owners(integration_client)
    yield fakes
    fakes.remove()


def _body(**overrides: Any) -> dict[str, Any]:
    start = datetime.now(UTC) + timedelta(days=3)
    body: dict[str, Any] = {
        "client_draft_id": str(uuid4()),
        "type": "private",
        "title": "Evening board games",
        "description": "Bring a favourite board game and meet new people in the city.",
        "category_id": str(CATEGORY_ID),
        "languages": ["ru"],
        "start_at": start.isoformat(),
        "end_at": (start + timedelta(hours=3)).isoformat(),
        "city_id": str(CITY_ID),
        "location": {
            "place_id": None,
            "address": {"text": "Abay Ave 10, Almaty", "point": {"lat": 43.2567, "lng": 76.9286}},
        },
        "capacity": 8,
        "join_policy": "open",
    }
    body.update(overrides)
    return body


def _outbox(event_id: str) -> list[tuple[str, dict[str, Any]]]:
    async def query(session: Any) -> list[tuple[str, dict[str, Any]]]:
        rows = await session.execute(
            select(OutboxEventModel)
            .where(OutboxEventModel.payload["event_id"].astext == event_id)
            .order_by(OutboxEventModel.aggregate_seq)
        )
        return [(row.name, dict(row.payload)) for row in rows.scalars()]

    return run_db_operation(query)


def _transitions(event_id: str) -> list[tuple[str | None, str, str]]:
    async def query(session: Any) -> list[tuple[str | None, str, str]]:
        rows = await session.execute(
            select(EventStateTransitionModel).where(
                EventStateTransitionModel.event_id == UUID(event_id)
            )
        )
        return [(row.from_state, row.to_state, row.actor_kind) for row in rows.scalars()]

    return run_db_operation(query)


def _create(client: TestClient, settings: Any, body: dict[str, Any]) -> Any:
    organizer = new_user(client, settings)
    return client.post("/v1/events", json=body, headers=headers_for(organizer)), organizer


def test_a_private_event_is_published_with_its_history_row_and_event(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    response, organizer = _create(integration_client, integration_settings, _body())

    assert response.status_code == 201, response.text
    body = response.json()
    event_id = body["event"]["event_id"]
    assert (body["outcome"], body["event"]["state"]) == ("published", "published")
    assert _transitions(event_id) == [(None, "published", "organizer")]
    (name, payload), *rest = _outbox(event_id)
    assert (name, rest) == ("events.event.published", [])
    assert set(payload) == PUBLISHED_KEYS
    assert (payload["via"], payload["is_resume"], payload["review_round"]) == ("direct", False, 0)
    assert payload["organizer_id"] == str(organizer.id)


def test_a_public_event_goes_to_pilot_review_with_the_review_deadlines(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    response, _ = _create(integration_client, integration_settings, _body(type="public"))

    assert response.status_code == 201, response.text
    event_id = response.json()["event"]["event_id"]
    assert response.json()["outcome"] == "under_review"
    assert _transitions(event_id) == [(None, "under_review", "organizer")]
    ((name, payload),) = _outbox(event_id)
    assert name == "events.event.review_requested"
    assert set(payload) == REVIEW_REQUESTED_KEYS
    assert (payload["reasons"], payload["review_round"], payload["always_review"]) == (
        ["pilot"],
        1,
        False,
    )
    requested = datetime.fromisoformat(payload["requested_at"])
    assert datetime.fromisoformat(payload["due_at"]) - requested == timedelta(hours=24)
    assert datetime.fromisoformat(payload["target_due_at"]) > requested


def test_a_public_pair_with_open_joining_is_switched_to_approval(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    response, _ = _create(
        integration_client, integration_settings, _body(type="public", capacity=2)
    )

    assert response.status_code == 201, response.text
    event = response.json()["event"]
    assert (event["join_policy"], response.json()["join_policy_adjusted"]) == ("approval", True)
    assert event["review"]["reasons"] == ["two_person_public_event", "pilot_pre_review"]


def test_a_repeated_client_draft_id_returns_the_event_without_a_second_publication(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    organizer = new_user(integration_client, integration_settings)
    body = _body()

    first = integration_client.post("/v1/events", json=body, headers=headers_for(organizer))
    second = integration_client.post("/v1/events", json=body, headers=headers_for(organizer))

    assert (first.status_code, second.status_code) == (201, 201)
    assert second.json()["event"]["event_id"] == first.json()["event"]["event_id"]
    event_id = first.json()["event"]["event_id"]
    assert len(_outbox(event_id)) == 1
    assert len(_transitions(event_id)) == 1


def test_a_clear_stop_word_match_refuses_and_saves_nothing(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    owners.screening.verdict = ScreeningVerdict.CLEAR
    body = _body()

    response, organizer = _create(integration_client, integration_settings, body)

    assert response.status_code == 422, response.text
    details = response.json()["details"]
    assert (details["error_code"], details["rule_reference"]) == (
        "EVENT_CONTENT_PROHIBITED",
        "P19",
    )

    async def count(session: Any) -> int:
        rows = await session.execute(
            select(EventModel.id).where(EventModel.client_draft_id == UUID(body["client_draft_id"]))
        )
        return len(rows.all())

    assert run_db_operation(count) == 0


def test_an_unverified_phone_or_missing_acknowledgment_refuses_before_anything_is_saved(
    integration_client: TestClient, integration_settings: Any, owners: Owners
) -> None:
    owners.eligibility = FakeEligibility(phone_verified=False)
    phone, _ = _create(integration_client, integration_settings, _body())
    owners.eligibility = FakeEligibility(acknowledged=False)
    acknowledgment, _ = _create(integration_client, integration_settings, _body())

    assert phone.status_code == acknowledgment.status_code == 403
    assert phone.json()["details"]["error_code"] == "PHONE_VERIFICATION_REQUIRED"
    assert acknowledgment.json()["details"]["error_code"] == "ORGANIZER_ACKNOWLEDGMENT_REQUIRED"
