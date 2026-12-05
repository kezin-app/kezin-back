"""The section split of My events (Q-PLANS-1; BRQ-08 S1, A3; D-PLN-41)."""

from datetime import datetime, timedelta

import pytest

from app.modules.plans.domain.enums import PlanItemRelation, PlanItemRole, PlanSection
from app.modules.plans.domain.rules.sections import is_listed_in_past, section_of
from tests.plans.fakes import NOW

HOUR = timedelta(hours=1)


@pytest.mark.parametrize(
    ("start", "end", "cancelled", "expected"),
    [
        (NOW + HOUR, NOW + 3 * HOUR, False, PlanSection.UPCOMING),
        (NOW - HOUR, NOW + HOUR, False, PlanSection.UPCOMING),  # in progress stays upcoming
        (NOW - 3 * HOUR, NOW, False, PlanSection.PAST),  # the end itself is past
        (NOW + HOUR, NOW + 3 * HOUR, True, PlanSection.UPCOMING),  # cancelled before start
        (NOW, NOW + 2 * HOUR, True, PlanSection.PAST),  # cancelled moves at start
        (NOW - 3 * HOUR, NOW - HOUR, True, PlanSection.PAST),
    ],
)
def test_section_of(start: datetime, end: datetime, cancelled: bool, expected: PlanSection) -> None:
    cancelled_at = NOW - 24 * HOUR if cancelled else None
    assert section_of(NOW, start_at=start, end_at=end, cancelled_at=cancelled_at) is expected


def test_past_lists_organized_events_and_participations_only() -> None:
    assert is_listed_in_past(PlanItemRole.ORGANIZER, PlanItemRelation.ORGANIZING)
    assert is_listed_in_past(PlanItemRole.PARTICIPANT, PlanItemRelation.GOING)
    assert not is_listed_in_past(PlanItemRole.PARTICIPANT, PlanItemRelation.WAITLISTED)
    assert not is_listed_in_past(PlanItemRole.PARTICIPANT, PlanItemRelation.PENDING)
