from app.common.events.jobs import JobDefinition
from app.modules.notifications.application.dto import NotificationDeps


def build_staff_alerts_jobs(deps: NotificationDeps) -> tuple[JobDefinition, ...]:
    """The `staff_alerts` jobs arrive with their story (stories.yaml epic 20)."""
    return ()
