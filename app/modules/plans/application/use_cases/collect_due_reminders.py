import logging
from collections.abc import Sequence
from datetime import datetime
from typing import Final

from app.modules.plans.domain.entities import PlanReminder
from app.modules.plans.domain.interfaces.repositories import PlanReminderRepository
from app.modules.plans.domain.rules.reminders import SWEEP_MAX_LATENESS

logger = logging.getLogger(__name__)

SWEEP_BATCH_LIMIT: Final = 200


class CollectDueRemindersUseCase:
    """The first step of `plans.sweep_reminders` (`plans.md` §7; Decision D-18): cancel the
    scheduled reminders more than 15 minutes past their time (they are never sent), then list
    the scheduled reminders whose time has come, earliest first, for the same fire-time re-check
    as `plans.send_reminder`. `now` is the tick of the run. The caller owns the transaction."""

    def __init__(self, reminders: PlanReminderRepository) -> None:
        self._reminders = reminders

    async def execute(self, now: datetime) -> Sequence[PlanReminder]:
        cancelled = await self._reminders.cancel_overdue(now - SWEEP_MAX_LATENESS, now)
        if cancelled:
            logger.info("plans_reminders_expired count=%s", cancelled)
        return await self._reminders.list_due(now, SWEEP_BATCH_LIMIT)
