from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from app.modules.events.domain.entities import Event, GeoPoint
from app.modules.events.domain.enums import EventLanguage, EventState, EventType, JoinPolicy

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def event_entity(**overrides: Any) -> Event:
    """A published Public Event entity; `overrides` replace any field."""
    event = Event(
        id=uuid4(),
        organizer_id=uuid4(),
        client_draft_id=uuid4(),
        type=EventType.PUBLIC,
        state=EventState.PUBLISHED,
        title="Evening board games",
        description="Bring a favourite board game and meet new people in the city.",
        category_id=uuid4(),
        languages=(EventLanguage.RU,),
        city_id=uuid4(),
        district_id=None,
        start_at=NOW + timedelta(days=2),
        end_at=NOW + timedelta(days=2, hours=3),
        location_place_id=None,
        location_address="Abay Ave 10, Almaty",
        location_point=GeoPoint(latitude=43.2567, longitude=76.9286),
        meeting_point=None,
        capacity=10,
        join_policy=JoinPolicy.OPEN,
        join_policy_adjusted=False,
        restriction=None,
        skill_level=None,
        equipment=None,
        cost=None,
        review_reasons=None,
        always_review=False,
        review_requested_at=None,
        review_target_due_at=None,
        review_due_at=None,
        post_review_flagged=False,
        return_reason=None,
        hidden_reason=None,
        removed_at=None,
        first_published_at=NOW,
        review_round=0,
        unpublished_by_account_status=False,
        published_at=NOW,
        started_emitted_at=None,
        cancellation=None,
        completed_at=None,
        created_at=NOW,
        updated_at=NOW,
        deleted_at=None,
    )
    return replace(event, **overrides)
