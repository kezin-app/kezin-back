from app.common.events.subscriber import Subscriber
from app.modules.plans.application.dto import PlansDeps


def build_events_subscribers(deps: PlansDeps) -> tuple[Subscriber, ...]:
    """Organizer-side item reactions to `events.event.*` and `users.user.deleted` arrive
    with story 18-3 (plans-design.md)."""
    return ()
