from app.common.events.subscriber import Subscriber
from app.modules.plans.application.dto import PlansDeps
from app.modules.plans.application.subscribers.events import build_events_subscribers
from app.modules.plans.application.subscribers.participations import (
    build_participations_subscribers,
)
from app.modules.plans.application.subscribers.reminders import build_reminders_subscribers


def build_plans_subscribers(deps: PlansDeps) -> tuple[Subscriber, ...]:
    """Every reaction of the module to an outbox event (`plans.md` §6.2), grouped by story so
    parallel stories do not edit the same file: participant items (18-2), organizer items and
    cleanup (18-3), reminder scheduling (18-5)."""
    return (
        *build_participations_subscribers(deps),
        *build_events_subscribers(deps),
        *build_reminders_subscribers(deps),
    )
