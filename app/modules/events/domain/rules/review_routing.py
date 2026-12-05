from dataclasses import dataclass

from app.common.contracts.text_screening import ScreeningVerdict
from app.modules.events.domain.entities import EventRestriction
from app.modules.events.domain.enums import EventState, EventType, ReviewReason

PILOT_FREE_RECORDED_EVENTS = 3
PUBLIC_PAIR_CAPACITY = 2


@dataclass(frozen=True)
class ReviewRouting:
    target_state: EventState
    reasons: tuple[ReviewReason, ...]
    always_review: bool
    post_review_flagged: bool


def route_event_for_review(
    *,
    event_type: EventType,
    capacity: int,
    restriction: EventRestriction | None,
    screening_verdict: ScreeningVerdict,
    pilot_enabled: bool,
    recorded_events_held: int,
) -> ReviewRouting:
    """Where a publish or a resubmission goes (BRQ-04 S1.5, S4, S5.3, S5.4, A12-A14, R10).

    Private events are published unless a gender restriction or an ambiguous match sends them to
    review (Decision Q-EVENTS-2). Public events always go to review for capacity 2, a gender
    restriction or an ambiguous match; otherwise the pilot decides, and an organizer with three
    recorded events skips it. Review that is never skipped sets `always_review`.
    """
    always_reasons: list[ReviewReason] = []
    if event_type is EventType.PUBLIC and capacity == PUBLIC_PAIR_CAPACITY:
        always_reasons.append(ReviewReason.TWO_PERSON)
    if restriction is not None and restriction.gender is not None:
        always_reasons.append(ReviewReason.GENDER_RESTRICTED)
    if screening_verdict is ScreeningVerdict.AMBIGUOUS:
        always_reasons.append(ReviewReason.STOP_WORD_AMBIGUOUS)
    pilot_review = (
        event_type is EventType.PUBLIC
        and pilot_enabled
        and recorded_events_held < PILOT_FREE_RECORDED_EVENTS
    )
    if always_reasons:
        reasons = (*always_reasons, ReviewReason.PILOT) if pilot_review else tuple(always_reasons)
        return ReviewRouting(EventState.UNDER_REVIEW, reasons, True, False)
    if pilot_review:
        return ReviewRouting(EventState.UNDER_REVIEW, (ReviewReason.PILOT,), False, False)
    return ReviewRouting(
        EventState.PUBLISHED,
        (),
        False,
        post_review_flagged=event_type is EventType.PUBLIC,
    )
