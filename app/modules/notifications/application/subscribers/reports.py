from app.common.events.subscriber import Subscriber
from app.modules.notifications.application.dto import NotificationDeps


def build_reports_subscribers(deps: NotificationDeps) -> tuple[Subscriber, ...]:
    """The `reports` reactions arrive with their story (stories.yaml epic 20)."""
    return ()
