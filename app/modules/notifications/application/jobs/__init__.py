from app.common.events.jobs import JobDefinition
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.application.jobs.check_off import build_check_off_jobs
from app.modules.notifications.application.jobs.delivery import build_delivery_jobs
from app.modules.notifications.application.jobs.marketing import build_marketing_jobs
from app.modules.notifications.application.jobs.purge import build_purge_jobs
from app.modules.notifications.application.jobs.staff_alerts import build_staff_alerts_jobs


def build_notification_jobs(deps: NotificationDeps) -> tuple[JobDefinition, ...]:
    """Every job of the module, called once from `build_module_jobs()`. Each group file belongs
    to one story. Cron is UTC (notifications SPEC N-7)."""
    return (
        *build_delivery_jobs(deps),
        *build_check_off_jobs(deps),
        *build_marketing_jobs(deps),
        *build_purge_jobs(deps),
        *build_staff_alerts_jobs(deps),
    )
