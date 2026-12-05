from app.common.events.subscriber import Subscriber
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.application.subscribers.account import build_account_subscribers
from app.modules.notifications.application.subscribers.chats import build_chats_subscribers
from app.modules.notifications.application.subscribers.events import build_events_subscribers
from app.modules.notifications.application.subscribers.invitations import (
    build_invitations_subscribers,
)
from app.modules.notifications.application.subscribers.joins import build_joins_subscribers
from app.modules.notifications.application.subscribers.plans import build_plans_subscribers
from app.modules.notifications.application.subscribers.reports import build_reports_subscribers
from app.modules.notifications.application.subscribers.staff import build_staff_subscribers
from app.modules.notifications.application.subscribers.staff_push import (
    build_staff_push_subscribers,
)


def build_notification_subscribers(deps: NotificationDeps) -> tuple[Subscriber, ...]:
    """Every reaction of the module to an outbox event, grouped by producer. Each group file
    belongs to one story, so stories do not edit the same file."""
    return (
        *build_account_subscribers(deps),
        *build_events_subscribers(deps),
        *build_joins_subscribers(deps),
        *build_invitations_subscribers(deps),
        *build_chats_subscribers(deps),
        *build_plans_subscribers(deps),
        *build_reports_subscribers(deps),
        *build_staff_subscribers(deps),
        *build_staff_push_subscribers(deps),
    )
