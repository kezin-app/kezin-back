"""`ReliabilityReader` of participations (`_ports.md`, `participations.md` §3; BRQ-02 S3, R1, R4,
AC5; BRQ-13 S3 step 2). Reliability is computed on read over the latest counted samples and never
stored. The caller (users) enforces that only the owner or staff see it.
"""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.reliability import OwnReliability, RestrictionInfo
from app.modules.participations.domain.entities import Restriction
from app.modules.participations.domain.interfaces.repositories import ReliabilityRepository
from app.modules.participations.domain.rules.reliability import (
    RELIABILITY_WINDOW,
    score_reliability,
)


def _to_info(restriction: Restriction, now: datetime) -> RestrictionInfo:
    return RestrictionInfo(
        restriction_id=restriction.id,
        decision_id=restriction.decision_id,
        user_id=restriction.user_id,
        source=restriction.source.value,
        active=restriction.active and (restriction.ends_at is None or restriction.ends_at > now),
        reason_code=restriction.reason_code,
        applied_at=restriction.applied_at,
        ends_at=restriction.ends_at,
    )


def _longest(restrictions: Sequence[Restriction]) -> Restriction | None:
    """The active row with the latest `ends_at`; open-ended (None) wins (`_ports.md`)."""
    if not restrictions:
        return None
    open_ended = [restriction for restriction in restrictions if restriction.ends_at is None]
    if open_ended:
        return max(open_ended, key=lambda restriction: restriction.applied_at)
    return max(restrictions, key=lambda restriction: restriction.ends_at or restriction.applied_at)


class ParticipationsReliabilityReader:
    def __init__(self, reliability: ReliabilityRepository, clock: Clock = utc_now) -> None:
        self._reliability = reliability
        self._clock = clock

    async def get_own_reliability(self, user_id: UUID) -> OwnReliability:
        now = self._clock()
        score = score_reliability(
            await self._reliability.list_latest_counted_samples(user_id, RELIABILITY_WINDOW)
        )
        restriction = _longest(await self._reliability.list_active_restrictions(user_id, now))
        return OwnReliability(
            reliability_percent=score.percent,
            counted_confirmations=score.counted,
            attended=score.attended,
            restriction=None if restriction is None else _to_info(restriction, now),
        )

    async def get_restriction(self, restriction_id: UUID) -> RestrictionInfo | None:
        restriction = await self._reliability.get_restriction(restriction_id)
        return None if restriction is None else _to_info(restriction, self._clock())
