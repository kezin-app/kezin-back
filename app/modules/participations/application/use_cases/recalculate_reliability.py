import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.automated_decisions import (
    AutomatedDecisionNotActive,
    AutomatedDecisionService,
)
from app.modules.participations.domain.enums import RestrictionSource
from app.modules.participations.domain.interfaces.repositories import ReliabilityRepository
from app.modules.participations.domain.rules.reliability import (
    RELIABILITY_THRESHOLD_PERCENT,
    RELIABILITY_WINDOW,
    ReliabilityAction,
    decide_reliability_action,
    score_reliability,
)

logger = logging.getLogger(__name__)


class RecalculateReliabilityUseCase:
    """Job `participations.recalculate_reliability(user_id)` (BRQ-02 S3 steps 2-5, R4; BRQ-11 S4,
    A10; AD-17). It only reports facts to reports: below the threshold → `record_applied`,
    recovered → `report_metric_recovered`. The restriction itself changes when reports' event
    arrives. The per-user lock is taken before reports' decision row."""

    def __init__(
        self,
        reliability: ReliabilityRepository,
        decisions: AutomatedDecisionService,
        session: AsyncSession,
        clock: Clock = utc_now,
    ) -> None:
        self._reliability = reliability
        self._decisions = decisions
        self._session = session
        self._clock = clock

    async def execute(self, user_id: UUID) -> ReliabilityAction:
        await self._reliability.lock_user(user_id)
        now = self._clock()
        samples = await self._reliability.list_latest_counted_samples(user_id, RELIABILITY_WINDOW)
        score = score_reliability(samples)
        automated = [
            restriction
            for restriction in await self._reliability.list_active_restrictions(user_id, now)
            if restriction.source is RestrictionSource.AUTOMATED
        ]
        active_decision_id = automated[0].decision_id if automated else None
        action = decide_reliability_action(score, active_decision_id)
        if action is ReliabilityAction.APPLY and score.percent is not None:
            await self._decisions.record_applied(
                self._session,
                user_id,
                "approval_only_joining",
                "event",
                samples[0].event_id,  # the newest counted sample
                "attendance_last_10_confirmed",
                score.percent,
                RELIABILITY_THRESHOLD_PERCENT,
                now,
            )
        elif action is ReliabilityAction.RECOVER and score.percent is not None:
            for restriction in automated:
                try:
                    await self._decisions.report_metric_recovered(
                        self._session, restriction.decision_id, score.percent, now
                    )
                except AutomatedDecisionNotActive:
                    logger.info(
                        "participations_reliability_decision_not_active decision_id=%s",
                        restriction.decision_id,
                    )
        logger.info(
            "participations_reliability_recalculated user_id=%s percent=%s counted=%s action=%s",
            user_id,
            score.percent,
            score.counted,
            action.value,
        )
        return action
