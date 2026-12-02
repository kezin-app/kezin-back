from uuid import UUID

from app.common.contracts.app_config import AppConfigReader
from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.text_screening import ScreeningVerdict
from app.modules.events.application.dto import EventTransition, PublishTransition, ReviewTransition
from app.modules.events.domain.entities import EventRestriction
from app.modules.events.domain.enums import EventState, EventType, PublishVia
from app.modules.events.domain.rules.review_routing import ReviewRouting, route_event_for_review

PILOT_PRE_REVIEW_KEY = "events.pilot_pre_review_enabled"


async def decide_event_routing(
    *,
    organizer_id: UUID,
    event_type: EventType,
    capacity: int,
    restriction: EventRestriction | None,
    screening_verdict: ScreeningVerdict,
    app_config: AppConfigReader,
    attendance_stats: AttendanceStatsReader,
) -> ReviewRouting:
    """Reads the pilot flag and the organizer's recorded events, then applies the review rules
    (BRQ-04 S1.5, S4, A12-A14). Private events do not read the pilot flag.
    """
    pilot_enabled = False
    recorded_events_held = 0
    if event_type is EventType.PUBLIC:
        pilot_enabled = await app_config.get_bool(PILOT_PRE_REVIEW_KEY)
        stats = (await attendance_stats.get_profile_stats([organizer_id])).get(organizer_id)
        recorded_events_held = 0 if stats is None else stats.recorded_events_held
    return route_event_for_review(
        event_type=event_type,
        capacity=capacity,
        restriction=restriction,
        screening_verdict=screening_verdict,
        pilot_enabled=pilot_enabled,
        recorded_events_held=recorded_events_held,
    )


def routing_transition(routing: ReviewRouting, via: PublishVia) -> EventTransition:
    """The state change a routing decision asks `transition_event` for."""
    if routing.target_state is EventState.PUBLISHED:
        return PublishTransition(via, routing.post_review_flagged)
    return ReviewTransition(routing.reasons, routing.always_review)
