"""The edit rules of BRQ-04 A8 and A9."""

from datetime import timedelta

import pytest

from app.modules.events.domain.entities import EventRestriction
from app.modules.events.domain.enums import RestrictionGender, RestrictionJustification
from app.modules.events.domain.rules.edit_rules import (
    capacity_fits_joined,
    counted_as_cancellation,
    is_near_start,
    restriction_is_tightened,
)
from tests.factories.events import NOW

JUSTIFICATION = RestrictionJustification.COMFORT_AND_TRUST_IN_GROUP


def _restriction(
    age_min: int | None = None,
    age_max: int | None = None,
    gender: RestrictionGender | None = None,
    justification: RestrictionJustification = JUSTIFICATION,
) -> EventRestriction:
    return EventRestriction(age_min, age_max, gender, justification)


@pytest.mark.parametrize(
    ("before", "after", "tightened"),
    [
        (None, _restriction(age_min=25), True),
        (None, None, False),
        (_restriction(age_min=25), None, False),
        (_restriction(age_min=25), _restriction(age_min=30), True),
        (_restriction(age_min=25), _restriction(age_min=20), False),
        (_restriction(age_min=25), _restriction(age_max=40), True),
        (_restriction(age_max=40), _restriction(age_max=35), True),
        (_restriction(age_max=40), _restriction(age_max=45), False),
        (_restriction(age_max=40), _restriction(age_min=18), True),
        (_restriction(age_min=25), _restriction(age_min=25), False),
        (_restriction(gender=RestrictionGender.FEMALE), _restriction(), False),
        (_restriction(age_min=25), _restriction(age_min=25, gender=RestrictionGender.MALE), True),
        (
            _restriction(gender=RestrictionGender.FEMALE),
            _restriction(gender=RestrictionGender.MALE),
            True,
        ),
        (
            _restriction(age_min=25),
            _restriction(
                age_min=25, justification=RestrictionJustification.AGE_APPROPRIATE_ACTIVITY
            ),
            False,
        ),
    ],
)
def test_a_restriction_is_tightened_only_when_it_excludes_someone_it_admitted(
    before: EventRestriction | None, after: EventRestriction | None, tightened: bool
) -> None:
    assert restriction_is_tightened(before, after) is tightened


@pytest.mark.parametrize(
    ("capacity", "joined", "fits"),
    [(5, 4, True), (5, 5, False), (2, 0, True), (2, 1, True), (2, 2, False)],
)
def test_the_organizer_takes_a_place_so_seats_are_capacity_minus_one(
    capacity: int, joined: int, fits: bool
) -> None:
    assert capacity_fits_joined(capacity, joined) is fits


@pytest.mark.parametrize(("hours", "near"), [(0.5, True), (2, True), (2.1, False), (30, False)])
def test_the_last_two_hours_before_the_start_are_tracked(hours: float, near: bool) -> None:
    assert is_near_start(NOW + timedelta(hours=hours), NOW) is near


@pytest.mark.parametrize(
    ("left", "confirmed", "near", "counted"),
    [
        (2, 4, True, True),
        (1, 4, True, False),
        (3, 4, True, True),
        (2, 4, False, False),
        (1, 0, True, False),
        (0, 0, True, False),
    ],
)
def test_half_of_the_confirmed_leaving_after_a_near_start_change_counts_as_a_cancellation(
    left: int, confirmed: int, near: bool, counted: bool
) -> None:
    assert (
        counted_as_cancellation(
            left_after_change_count=left,
            confirmed_count_at_change=confirmed,
            within_two_hours_of_start=near,
        )
        is counted
    )
