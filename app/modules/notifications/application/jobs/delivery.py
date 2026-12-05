from app.common.events.jobs import JobDefinition
from app.modules.notifications.application.dto import NotificationDeps


def build_delivery_jobs(deps: NotificationDeps) -> tuple[JobDefinition, ...]:
    """The `delivery` jobs arrive with their story (stories.yaml epic 20)."""
    return ()
