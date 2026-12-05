"""The one join evaluator: refusals in contract order, the join mode and the full flag."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.common.contracts.eligibility import ParticipantEligibility
from app.common.contracts.event_facts import EventFacts, EventRestrictionFacts
from app.modules.participations.domain.entities import EventCounter
from app.modules.participations.domain.rules.join_rules import (
    JoinFacts,
    JoinMode,
    JoinRefusal,
    evaluate_join,
)

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)
START = NOW + timedelta(days=2)
VIEWER = uuid4()
ORGANIZER = uuid4()


def event(**changes: object) -> EventFacts:
    base = EventFacts(
        event_id=uuid4(),
        organizer_id=ORGANIZER,
        type="public",
        state="published",
        title="Run",
        category_id=uuid4(),
        city_id=uuid4(),
        start_at=START,
        end_at=START + timedelta(hours=2),
        capacity=3,
        join_policy="open",
        restriction=None,
        place_id=None,
        place_name=None,
        location_text="Park",
        location_lat=43.2,
        location_lng=76.9,
        meeting_point_text=None,
        cover_media_id=None,
        cancelled_at=None,
        first_published_at=NOW,
        last_material_change_at=None,
        review_round=0,
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def counter(event_id: UUID, *, going: int = 0, joinable: bool = True) -> EventCounter:
    return EventCounter(
        event_id=event_id,
        organizer_id=ORGANIZER,
        capacity=3,
        going_count=going,
        start_at=START,
        end_at=START + timedelta(hours=2),
        last_material_change_at=None,
        joinable=joinable,
        going_count_at_start=None,
        start_processed_at=None,
        cancelled_at=None,
    )


ELIGIBLE = ParticipantEligibility(
    account_status="active",
    phone_verified=True,
    participant_acknowledgment_accepted=True,
    age_years=30,
    gender=None,
)


def facts(
    event_facts: EventFacts | None = None,
    *,
    going: int = 0,
    joinable: bool = True,
    no_counter: bool = False,
    viewer: UUID = VIEWER,
    now: datetime = NOW,
    eligibility: ParticipantEligibility | None = ELIGIBLE,
    restricted: bool = False,
    blocked: bool = False,
    join_right: bool = False,
) -> JoinFacts:
    event_facts = event_facts or event()
    return JoinFacts(
        event=event_facts,
        counter=None
        if no_counter
        else counter(event_facts.event_id, going=going, joinable=joinable),
        viewer_id=viewer,
        now=now,
        eligibility=eligibility,
        restricted=restricted,
        blocked_by_organizer=blocked,
        has_join_right=join_right,
    )


def test_an_open_event_with_seats_joins_instantly() -> None:
    verdict = evaluate_join(facts())

    assert verdict.allowed
    assert verdict.mode is JoinMode.INSTANT
    assert verdict.full is False


def test_approval_or_the_reliability_restriction_turns_the_join_into_a_request() -> None:
    assert evaluate_join(facts(event(join_policy="approval"))).mode is JoinMode.REQUEST
    assert evaluate_join(facts(restricted=True)).mode is JoinMode.REQUEST


def test_a_taken_event_is_full_but_still_allowed_for_the_waitlist() -> None:
    verdict = evaluate_join(facts(going=2))

    assert verdict.allowed
    assert verdict.full is True


@pytest.mark.parametrize(
    ("join_facts", "refusal"),
    [
        (facts(event(state="draft")), JoinRefusal.NOT_JOINABLE),
        (facts(no_counter=True), JoinRefusal.NOT_JOINABLE),
        (facts(joinable=False), JoinRefusal.NOT_JOINABLE),
        (facts(now=START), JoinRefusal.STARTED),
        (facts(viewer=ORGANIZER), JoinRefusal.ORGANIZER),
        (
            facts(eligibility=replace(ELIGIBLE, account_status="suspended")),
            JoinRefusal.ACCOUNT_SUSPENDED,
        ),
        (
            facts(eligibility=replace(ELIGIBLE, phone_verified=False)),
            JoinRefusal.PHONE_VERIFICATION_REQUIRED,
        ),
        (
            facts(eligibility=replace(ELIGIBLE, participant_acknowledgment_accepted=False)),
            JoinRefusal.RISK_ACKNOWLEDGMENT_REQUIRED,
        ),
        (
            facts(event(restriction=EventRestrictionFacts(35, None, None, "x"))),
            JoinRefusal.RESTRICTION_NOT_MET,
        ),
        (
            facts(event(restriction=EventRestrictionFacts(None, 25, None, "x"))),
            JoinRefusal.RESTRICTION_NOT_MET,
        ),
        (
            facts(event(restriction=EventRestrictionFacts(None, None, "female", "x"))),
            JoinRefusal.GENDER_NOT_DECLARED,
        ),
        (
            facts(
                event(restriction=EventRestrictionFacts(None, None, "female", "x")),
                eligibility=replace(ELIGIBLE, gender="male"),
            ),
            JoinRefusal.RESTRICTION_NOT_MET,
        ),
        (facts(blocked=True), JoinRefusal.BLOCKED_BY_ORGANIZER),
        (facts(event(type="private")), JoinRefusal.JOIN_RIGHT_REQUIRED),
    ],
)
def test_each_rule_refuses_with_its_reason(join_facts: JoinFacts, refusal: JoinRefusal) -> None:
    assert evaluate_join(join_facts).refusal is refusal


def test_the_rules_run_in_contract_order() -> None:
    everything_wrong = facts(
        event(type="private", restriction=EventRestrictionFacts(40, None, None, "x")),
        now=START,
        eligibility=replace(ELIGIBLE, phone_verified=False),
        blocked=True,
    )

    assert evaluate_join(everything_wrong).refusal is JoinRefusal.STARTED
    after_start = replace(everything_wrong, now=NOW)
    assert evaluate_join(after_start).refusal is JoinRefusal.PHONE_VERIFICATION_REQUIRED
    assert (
        evaluate_join(after_start, check_preconditions=False).refusal
        is JoinRefusal.RESTRICTION_NOT_MET
    )


def test_a_private_join_right_admits_the_viewer() -> None:
    assert evaluate_join(facts(event(type="private"), join_right=True)).allowed
