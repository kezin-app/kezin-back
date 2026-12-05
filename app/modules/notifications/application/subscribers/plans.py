from app.common.events.subscriber import Subscriber
from app.modules.notifications.application.dto import NotificationDeps


def build_plans_subscribers(deps: NotificationDeps) -> tuple[Subscriber, ...]:
    """The `plans` reactions arrive with their story (stories.yaml epic 20)."""
    return ()
