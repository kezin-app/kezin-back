import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.modules.reports.domain.enums import ActionType
from app.modules.reports.domain.events import (
    age_check_expired_event,
    moderation_action_applied_event,
    moderation_action_ended_event,
)
from app.modules.reports.domain.interfaces.repositories import ModerationActionRepository

logger = logging.getLogger(__name__)

BATCH_SIZE = 200
# A reversal or a lifted automated decision has its own event; it never starts.
NO_APPLIED_EVENT = frozenset({ActionType.RESTORE, ActionType.LIFT_AUTOMATED_DECISION})


@dataclass(frozen=True)
class DispatchResult:
    started: int
    ended: int
    age_checks_expired: int
    failed: int


class DispatchModerationActionsUseCase:
    """`reports.dispatch_moderation_actions` (reports.md §7; BRQ-13 A5, A7, S2; AD-17).

    The only expiry clock of moderator restrictions and suspensions. In one tick, in this
    order: scheduled starts (ban cooling) emit `applied`, expiries emit `ended` with
    `lift_reason = expired`, and an age check that came due without a decision becomes
    `expired` and emits `reports.age_check.expired`. Every action is re-read under its row lock
    at fire time (AD-5): not reverted, time still due, bookkeeping column still empty. The
    bookkeeping column is set in the same transaction as the outbox row, so a redelivered tick
    emits nothing twice. One action runs in a savepoint: a failing one rolls back alone, is
    logged at ERROR and is left for the next run. One clock reading.
    """

    def __init__(
        self,
        actions: ModerationActionRepository,
        outbox: EventOutbox,
        session: AsyncSession,
        clock: Clock = utc_now,
    ) -> None:
        self._actions = actions
        self._outbox = outbox
        self._session = session
        self._clock = clock

    async def execute(self) -> DispatchResult:
        now = self._clock()
        started, failed_starts = await self._each(
            await self._actions.list_due_starts(now, BATCH_SIZE), self._start, now
        )
        ended, failed_ends = await self._each(
            await self._actions.list_due_ends(now, BATCH_SIZE), self._end, now
        )
        expired, failed_checks = await self._each(
            await self._actions.list_due_age_checks(now, BATCH_SIZE), self._expire_age_check, now
        )
        return DispatchResult(started, ended, expired, failed_starts + failed_ends + failed_checks)

    async def _each(
        self,
        action_ids: Sequence[UUID],
        handler: Callable[[UUID, datetime], Awaitable[bool]],
        now: datetime,
    ) -> tuple[int, int]:
        done = failed = 0
        for action_id in action_ids:
            try:
                async with self._session.begin_nested():
                    done += 1 if await handler(action_id, now) else 0
            except Exception:
                logger.exception("reports_action_dispatch_failed action_id=%s", action_id)
                failed += 1
        return done, failed

    async def _start(self, action_id: UUID, now: datetime) -> bool:
        action = await self._actions.lock_action(action_id)
        if (
            action is None
            or action.is_reverted
            or action.applied_emitted_at is not None
            or action.action_type in NO_APPLIED_EVENT
            or action.starts_at > now
        ):
            return False
        await self._outbox.emit(moderation_action_applied_event(action, occurred_at=now))
        await self._actions.mark_applied_emitted(action.id, now)
        return True

    async def _end(self, action_id: UUID, now: datetime) -> bool:
        action = await self._actions.lock_action(action_id)
        if (
            action is None
            or action.is_reverted
            or action.ended_emitted_at is not None
            or action.applied_emitted_at is None
            or action.ends_at is None
            or action.ends_at > now
        ):
            return False
        await self._outbox.emit(moderation_action_ended_event(action, ended_at=now))
        await self._actions.mark_ended_emitted(action.id, now)
        return True

    async def _expire_age_check(self, action_id: UUID, now: datetime) -> bool:
        action = await self._actions.lock_action(action_id)
        if (
            action is None
            or action.is_reverted
            or not action.is_suspected_minor
            or action.age_check_outcome is not None
            or action.age_check_due_at is None
            or action.age_check_due_at > now
        ):
            return False
        await self._actions.expire_age_check(action.id, now)
        await self._outbox.emit(age_check_expired_event(action, expired_at=now))
        return True
