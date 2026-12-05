from app.common.events.subscriber import Subscriber
from app.modules.plans.application.dto import PlansDeps


def build_reminders_subscribers(deps: PlansDeps) -> tuple[Subscriber, ...]:
    """The reminder scheduling reactions arrive with story 18-5 (plans-design.md)."""
    return ()
