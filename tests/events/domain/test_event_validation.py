"""Field rules of create and publish (BRQ-04 R2-R7, A4, A5, A17)."""

from datetime import timedelta
from uuid import uuid4

import pytest

from app.modules.events.domain.entities import EventRestriction
from app.modules.events.domain.enums import (
    EventType,
    JoinPolicy,
    RestrictionGender,
    RestrictionJustification,
)
from app.modules.events.domain.exceptions import (
    EventEndBeforeStartError,
    EventPhotoAltTextRequiredError,
    EventPhotoInvalidError,
    EventRestrictionInvalidError,
    EventRestrictionJustificationRequiredError,
    EventStartInPastError,
)
from app.modules.events.domain.rules.event_validation import (
    adjust_join_policy,
    validate_photo_inputs,
    validate_restriction,
    validate_schedule,
)
from tests.factories.events import NOW

JUSTIFICATION = RestrictionJustification.COMFORT_AND_TRUST_IN_GROUP


def _restriction(
    age_min: int | None = None,
    age_max: int | None = None,
    gender: RestrictionGender | None = None,
    justification: RestrictionJustification | None = JUSTIFICATION,
) -> EventRestriction:
    return EventRestriction(
        age_min=age_min, age_max=age_max, gender=gender, justification=justification
    )


def test_the_start_must_be_in_the_future_and_the_end_after_it() -> None:
    start = NOW + timedelta(days=1)

    validate_schedule(start, start + timedelta(hours=1), NOW)
    with pytest.raises(EventEndBeforeStartError):
        validate_schedule(start, start, NOW)
    with pytest.raises(EventStartInPastError):
        validate_schedule(NOW, NOW + timedelta(hours=1), NOW)


@pytest.mark.parametrize(
    "restriction",
    [_restriction(), _restriction(age_min=17), _restriction(age_min=30, age_max=25)],
)
def test_a_restriction_needs_an_adult_age_range_or_a_gender(restriction: EventRestriction) -> None:
    with pytest.raises(EventRestrictionInvalidError):
        validate_restriction(restriction)


def test_a_restriction_needs_a_justification() -> None:
    with pytest.raises(EventRestrictionJustificationRequiredError):
        validate_restriction(_restriction(gender=RestrictionGender.MALE, justification=None))
    validate_restriction(_restriction(age_min=18, age_max=18))
    validate_restriction(None)


def test_photos_are_at_most_five_distinct_files_each_with_an_alt_text() -> None:
    validate_photo_inputs(["a"] * 5, [uuid4() for _ in range(5)])
    with pytest.raises(EventPhotoInvalidError):
        validate_photo_inputs(["a"] * 6, [uuid4() for _ in range(6)])
    repeated = uuid4()
    with pytest.raises(EventPhotoInvalidError):
        validate_photo_inputs(["a", "b"], [repeated, repeated])
    with pytest.raises(EventPhotoAltTextRequiredError):
        validate_photo_inputs(["a", " "], [uuid4(), uuid4()])


@pytest.mark.parametrize(
    ("event_type", "capacity", "policy", "expected", "adjusted"),
    [
        (EventType.PUBLIC, 2, JoinPolicy.OPEN, JoinPolicy.APPROVAL, True),
        (EventType.PUBLIC, 2, JoinPolicy.APPROVAL, JoinPolicy.APPROVAL, False),
        (EventType.PUBLIC, 3, JoinPolicy.OPEN, JoinPolicy.OPEN, False),
        (EventType.PRIVATE, 2, JoinPolicy.OPEN, JoinPolicy.OPEN, False),
    ],
)
def test_only_a_public_pair_with_open_joining_is_switched_to_approval(
    event_type: EventType,
    capacity: int,
    policy: JoinPolicy,
    expected: JoinPolicy,
    adjusted: bool,
) -> None:
    outcome = adjust_join_policy(event_type, capacity, policy)

    assert (outcome.join_policy, outcome.adjusted) == (expected, adjusted)
