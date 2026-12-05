from datetime import datetime
from uuid import UUID

from app.modules.events.application.dto import CreateEventCommand
from app.modules.events.domain.entities import Event, GeoPoint
from app.modules.events.domain.enums import EventState, JoinPolicy


def build_event(
    *,
    event_id: UUID,
    organizer_id: UUID,
    command: CreateEventCommand,
    join_policy: JoinPolicy,
    join_policy_adjusted: bool,
    address: str,
    point: GeoPoint,
    place_id: UUID | None,
    district_id: UUID | None,
    now: datetime,
) -> Event:
    """An event as stored before its first state change: a never-published draft (events.md §2)."""
    attributes = command.attributes
    return Event(
        id=event_id,
        organizer_id=organizer_id,
        client_draft_id=command.client_draft_id,
        type=command.type,
        state=EventState.DRAFT,
        title=command.title.strip(),
        description=command.description.strip(),
        category_id=command.category_id,
        languages=command.languages,
        city_id=command.city_id,
        district_id=district_id,
        start_at=command.start_at,
        end_at=command.end_at,
        location_place_id=place_id,
        location_address=address,
        location_point=point,
        meeting_point=command.meeting_point,
        capacity=command.capacity,
        join_policy=join_policy,
        join_policy_adjusted=join_policy_adjusted,
        restriction=command.restriction,
        skill_level=None if attributes is None else attributes.skill_level,
        equipment=None if attributes is None else attributes.equipment,
        cost=None if attributes is None else attributes.cost,
        review_reasons=None,
        always_review=False,
        review_requested_at=None,
        review_target_due_at=None,
        review_due_at=None,
        post_review_flagged=False,
        return_reason=None,
        hidden_reason=None,
        removed_at=None,
        first_published_at=None,
        review_round=0,
        unpublished_by_account_status=False,
        published_at=None,
        started_emitted_at=None,
        cancellation=None,
        completed_at=None,
        created_at=now,
        updated_at=now,
        deleted_at=None,
    )
