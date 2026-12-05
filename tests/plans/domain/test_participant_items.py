"""Ordering rules of the participant items (story 18-2; D-PLN-20)."""

from uuid import uuid4

import pytest

from app.modules.plans.domain.enums import PlanItemRelation
from app.modules.plans.domain.rules.participant_items import (
    JOIN_REQUEST_AGGREGATE,
    PARTICIPATION_AGGREGATE,
    describes_current,
    is_replayed,
    item_aggregate,
)
from tests.plans.fakes import make_plan_item


@pytest.mark.parametrize(
    ("relation", "aggregate"),
    [
        (PlanItemRelation.GOING, PARTICIPATION_AGGREGATE),
        (PlanItemRelation.PENDING, JOIN_REQUEST_AGGREGATE),
        (PlanItemRelation.WAITLISTED, JOIN_REQUEST_AGGREGATE),
    ],
)
def test_the_stored_relation_names_the_aggregate_that_wrote_the_item(
    relation: PlanItemRelation, aggregate: str
) -> None:
    participation_id = uuid4()
    item = make_plan_item(relation=relation, participation_id=participation_id)

    assert item_aggregate(item) == (aggregate, participation_id)


def test_a_plain_waitlist_item_names_no_aggregate() -> None:
    assert item_aggregate(make_plan_item(relation=PlanItemRelation.WAITLISTED)) is None


def test_only_a_not_newer_event_of_the_same_aggregate_is_a_replay() -> None:
    participation_id = uuid4()
    item = make_plan_item(participation_id=participation_id, source_aggregate_seq=3)

    assert is_replayed(item, PARTICIPATION_AGGREGATE, participation_id, 3)
    assert not is_replayed(item, PARTICIPATION_AGGREGATE, participation_id, 4)
    assert not is_replayed(item, JOIN_REQUEST_AGGREGATE, participation_id, 1)
    assert not is_replayed(item, PARTICIPATION_AGGREGATE, uuid4(), 1)
    assert not is_replayed(None, PARTICIPATION_AGGREGATE, participation_id, 1)


def test_a_relation_is_current_only_with_the_same_participation() -> None:
    participation_id = uuid4()
    going = PlanItemRelation.GOING

    assert describes_current(going, participation_id, going, participation_id)
    assert not describes_current(going, participation_id, going, uuid4())
    assert not describes_current(going, participation_id, None, None)
    assert describes_current(PlanItemRelation.WAITLISTED, None, PlanItemRelation.WAITLISTED, None)
