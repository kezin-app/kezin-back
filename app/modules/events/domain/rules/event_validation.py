from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.modules.events.domain.entities import EventCost, EventRestriction
from app.modules.events.domain.enums import EventType, JoinPolicy
from app.modules.events.domain.exceptions import (
    EventCostDetailsRequiredError,
    EventEndBeforeStartError,
    EventLocationInvalidError,
    EventPhotoAltTextRequiredError,
    EventPhotoInvalidError,
    EventRestrictionInvalidError,
    EventRestrictionJustificationRequiredError,
    EventStartInPastError,
)

MIN_AGE = 18
MAX_PHOTOS = 5
PUBLIC_PAIR_CAPACITY = 2


@dataclass(frozen=True)
class JoinPolicyOutcome:
    join_policy: JoinPolicy
    adjusted: bool


def validate_schedule(start_at: datetime, end_at: datetime, now: datetime) -> None:
    """BRQ-04 R2: the end is after the start and the start is in the future."""
    if end_at <= start_at:
        raise EventEndBeforeStartError
    if start_at <= now:
        raise EventStartInPastError


def validate_location_choice(*, has_place: bool, has_address: bool) -> None:
    """Exactly one of a catalog place or a typed address (BRQ-04 S7.4, S7.5)."""
    if has_place == has_address:
        raise EventLocationInvalidError


def validate_restriction(restriction: EventRestriction | None) -> None:
    """BRQ-04 R5: an age range from 18 and/or a gender, with a justification."""
    if restriction is None:
        return
    has_age = restriction.age_min is not None or restriction.age_max is not None
    if not has_age and restriction.gender is None:
        raise EventRestrictionInvalidError
    if restriction.age_min is not None and restriction.age_min < MIN_AGE:
        raise EventRestrictionInvalidError
    if restriction.age_max is not None and restriction.age_max < (restriction.age_min or MIN_AGE):
        raise EventRestrictionInvalidError
    if restriction.justification is None:
        raise EventRestrictionJustificationRequiredError


def validate_cost(cost: EventCost | None) -> None:
    """BRQ-04 A4: a stated cost names what it covers."""
    if cost is None:
        return
    if not cost.covers.strip():
        raise EventCostDetailsRequiredError
    if cost.how_paid is not None and not cost.how_paid.strip():
        raise EventCostDetailsRequiredError


def validate_photo_inputs(alt_texts: Sequence[str], media_ids: Sequence[UUID]) -> None:
    """BRQ-04 R7, A17: up to five distinct photos, each with an alt text."""
    if len(alt_texts) > MAX_PHOTOS or len(set(media_ids)) != len(media_ids):
        raise EventPhotoInvalidError
    for index, alt_text in enumerate(alt_texts):
        if not alt_text.strip():
            raise EventPhotoAltTextRequiredError(index=index)


def adjust_join_policy(
    event_type: EventType, capacity: int, join_policy: JoinPolicy
) -> JoinPolicyOutcome:
    """BRQ-04 A5: a capacity-2 Public Event never joins freely."""
    if (
        event_type is EventType.PUBLIC
        and capacity == PUBLIC_PAIR_CAPACITY
        and join_policy is JoinPolicy.OPEN
    ):
        return JoinPolicyOutcome(JoinPolicy.APPROVAL, adjusted=True)
    return JoinPolicyOutcome(join_policy, adjusted=False)
