"""Shared helpers of the invitations API integration tests: a fake `EventReader` (the events
epic is not built) installed over the app's dependency."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.common.contracts.event_facts import EventFacts, EventViewerSummary
from app.core.dependencies import get_event_reader

NOW = datetime.now(UTC)


def make_event_facts(
    *,
    organizer_id: UUID,
    event_id: UUID | None = None,
    type: Literal["public", "private"] = "private",
    state: Literal[
        "draft", "under_review", "published", "hidden", "cancelled", "completed"
    ] = "published",
    start_at: datetime | None = None,
    title: str = "Board games night",
) -> EventFacts:
    start = start_at or NOW + timedelta(days=5)
    return EventFacts(
        event_id=event_id or uuid4(),
        organizer_id=organizer_id,
        type=type,
        state=state,
        title=title,
        category_id=uuid4(),
        city_id=uuid4(),
        start_at=start,
        end_at=start + timedelta(hours=2),
        capacity=10,
        join_policy="open",
        restriction=None,
        place_id=None,
        place_name=None,
        location_text="Secret street 1",
        location_lat=43.2,
        location_lng=76.9,
        meeting_point_text="By the door",
        cover_media_id=None,
        cancelled_at=None,
        first_published_at=None,
        last_material_change_at=None,
        review_round=0,
    )


class FakeEventReader:
    def __init__(self, *events: EventFacts) -> None:
        self.events: dict[UUID, EventFacts] = {event.event_id: event for event in events}

    def add(self, event: EventFacts) -> EventFacts:
        self.events[event.event_id] = event
        return event

    async def get_event(self, event_id: UUID) -> EventFacts | None:
        return self.events.get(event_id)

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]:
        return {i: self.events[i] for i in event_ids if i in self.events}

    async def list_upcoming_event_ids_by_organizer(self, organizer_id: UUID) -> Sequence[UUID]:
        return []

    async def get_viewer_summaries(
        self, event_ids: Sequence[UUID], viewer_id: UUID, language: str
    ) -> Mapping[UUID, EventViewerSummary]:
        return {}

    async def list_recommended_event_ids(
        self, city_id: UUID, category_ids: Sequence[UUID], starting_after: datetime, limit: int
    ) -> Sequence[UUID]:
        return []


def install_events(client: TestClient, *events: EventFacts) -> FakeEventReader:
    reader = FakeEventReader(*events)
    client.app.dependency_overrides[get_event_reader] = lambda: reader  # type: ignore[attr-defined]
    return reader


def remove_events(client: TestClient) -> None:
    client.app.dependency_overrides.pop(get_event_reader, None)  # type: ignore[attr-defined]


def assert_code(response: Any, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["details"]["error_code"] == code
