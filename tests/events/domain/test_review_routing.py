"""Where a publish goes: published or under review (BRQ-04 S1.5, S4, S5.3, S5.4, A12-A14, R10;
events-design.md §Review routing)."""

import pytest

from app.common.contracts.text_screening import ScreeningVerdict
from app.modules.events.domain.entities import EventRestriction
from app.modules.events.domain.enums import (
    EventState,
    EventType,
    RestrictionGender,
    RestrictionJustification,
    ReviewReason,
)
from app.modules.events.domain.rules.review_routing import ReviewRouting, route_event_for_review

FEMALE_ONLY = EventRestriction(
    age_min=None,
    age_max=None,
    gender=RestrictionGender.FEMALE,
    justification=RestrictionJustification.COMFORT_AND_TRUST_IN_GROUP,
)
AGE_ONLY = EventRestriction(
    age_min=25,
    age_max=40,
    gender=None,
    justification=RestrictionJustification.AGE_APPROPRIATE_ACTIVITY,
)


def _route(
    event_type: EventType,
    *,
    capacity: int = 8,
    restriction: EventRestriction | None = None,
    verdict: ScreeningVerdict = ScreeningVerdict.PASS,
    pilot: bool = True,
    recorded: int = 0,
) -> ReviewRouting:
    return route_event_for_review(
        event_type=event_type,
        capacity=capacity,
        restriction=restriction,
        screening_verdict=verdict,
        pilot_enabled=pilot,
        recorded_events_held=recorded,
    )


def test_a_clear_private_event_is_published_and_never_flagged() -> None:
    routing = _route(EventType.PRIVATE, restriction=AGE_ONLY)

    assert routing == ReviewRouting(EventState.PUBLISHED, (), False, False)


@pytest.mark.parametrize(
    ("restriction", "verdict", "reasons"),
    [
        (FEMALE_ONLY, ScreeningVerdict.PASS, (ReviewReason.GENDER_RESTRICTED,)),
        (None, ScreeningVerdict.AMBIGUOUS, (ReviewReason.STOP_WORD_AMBIGUOUS,)),
        (
            FEMALE_ONLY,
            ScreeningVerdict.AMBIGUOUS,
            (ReviewReason.GENDER_RESTRICTED, ReviewReason.STOP_WORD_AMBIGUOUS),
        ),
    ],
)
def test_a_private_event_with_a_gender_restriction_or_an_ambiguous_match_is_always_reviewed(
    restriction: EventRestriction | None,
    verdict: ScreeningVerdict,
    reasons: tuple[ReviewReason, ...],
) -> None:
    routing = _route(EventType.PRIVATE, restriction=restriction, verdict=verdict)

    assert routing == ReviewRouting(EventState.UNDER_REVIEW, reasons, True, False)


def test_a_public_event_goes_to_pilot_review_below_three_recorded_events() -> None:
    routing = _route(EventType.PUBLIC, recorded=2)

    assert routing == ReviewRouting(EventState.UNDER_REVIEW, (ReviewReason.PILOT,), False, False)


@pytest.mark.parametrize("pilot", [True, False])
def test_a_public_event_is_published_and_flagged_for_post_review_otherwise(pilot: bool) -> None:
    routing = _route(EventType.PUBLIC, pilot=pilot, recorded=3 if pilot else 0)

    assert routing == ReviewRouting(EventState.PUBLISHED, (), False, True)


def test_a_public_pair_is_always_reviewed_even_after_the_pilot_and_for_a_seasoned_organizer() -> (
    None
):
    routing = _route(EventType.PUBLIC, capacity=2, pilot=False, recorded=10)

    assert routing == ReviewRouting(
        EventState.UNDER_REVIEW, (ReviewReason.TWO_PERSON,), True, False
    )


def test_a_private_pair_is_not_a_two_person_review() -> None:
    assert _route(EventType.PRIVATE, capacity=2).target_state is EventState.PUBLISHED


def test_the_pilot_reason_is_added_to_the_always_review_reasons_while_it_applies() -> None:
    routing = _route(EventType.PUBLIC, capacity=2, restriction=FEMALE_ONLY, recorded=0)

    assert routing.reasons == (
        ReviewReason.TWO_PERSON,
        ReviewReason.GENDER_RESTRICTED,
        ReviewReason.PILOT,
    )
    assert routing.always_review is True
