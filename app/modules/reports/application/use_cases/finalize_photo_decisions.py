import logging
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.modules.reports.domain.events import moderation_action_finalized_event
from app.modules.reports.domain.interfaces.repositories import ModerationActionRepository
from app.modules.reports.domain.rules.photo_finalization import can_finalize

logger = logging.getLogger(__name__)

BATCH_SIZE = 200


@dataclass(frozen=True)
class FinalizePhotoDecisionsResult:
    finalized: int
    failed: int


class FinalizePhotoDecisionsUseCase:
    """`reports.finalize_photo_decisions` (reports.md §7; BRQ-11 R8, R10, A12, AC10, AC11; BRQ-13
    A18; D-E10-1).

    Emits `reports.moderation_action.finalized` for an image hide whose appeal window passed with
    no appeal pending (and, for an R13 system hide, whose case is decided or past its deadline);
    media then removes the file. Each action is re-read under its lock at fire time (AD-5) and
    `finalized_emitted_at` is set with the outbox row. One action runs in a savepoint: a failing
    one rolls back alone and is left for the next run. One clock reading.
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

    async def execute(self) -> FinalizePhotoDecisionsResult:
        now = self._clock()
        finalized = failed = 0
        for action_id in await self._actions.list_finalization_candidates(now, BATCH_SIZE):
            try:
                async with self._session.begin_nested():
                    done = await self._finalize(action_id, now)
            except Exception:
                logger.exception("reports_photo_finalize_failed action_id=%s", action_id)
                failed += 1
            else:
                finalized += 1 if done else 0
        return FinalizePhotoDecisionsResult(finalized, failed)

    async def _finalize(self, action_id: UUID, now: datetime) -> bool:
        state = await self._actions.finalization_state(action_id)
        if state is None or not can_finalize(state, now):
            return False
        await self._outbox.emit(moderation_action_finalized_event(state.action))
        await self._actions.mark_finalized_emitted(action_id, now)
        return True
