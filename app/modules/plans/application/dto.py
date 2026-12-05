from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock
from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.events.outbox import EventOutbox
from app.modules.plans.domain.interfaces.repositories import (
    PlanItemRepository,
    PlanReminderRepository,
)


@dataclass(frozen=True)
class PlansDeps:
    """Everything the module's subscribers and jobs need, built once in
    `app/core/dependencies.py` (`build_plans_deps`). Repositories and readers are per session, so
    each is a factory over the session of the delivery or the job run. A story that needs another
    factory (the reminder repository of story 18-5) appends a field here and its binding there."""

    items_for: Callable[[AsyncSession], PlanItemRepository]
    accounts_for: Callable[[AsyncSession], AccountReader]
    events_for: Callable[[AsyncSession], EventReader]
    memberships_for: Callable[[AsyncSession], EventMembershipReader]
    outbox_for: Callable[[AsyncSession], EventOutbox]
    clock: Clock
    # Story 18-5: the reminder schedule.
    reminders_for: Callable[[AsyncSession], PlanReminderRepository]
