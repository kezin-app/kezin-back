from app.common.events.subscriber import Subscriber
from app.modules.plans.application.dto import PlansDeps


def build_participations_subscribers(deps: PlansDeps) -> tuple[Subscriber, ...]:
    """Participant-side item reactions to `participations.*` events arrive with story
    18-2 (plans-design.md)."""
    return ()
