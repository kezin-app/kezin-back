"""Reliability rules (BRQ-05 R10, BRQ-02 S3, R4; BRQ-11 S4, A10; D-P5): constants, not settings.

Reliability is computed on read over the latest counted samples and never stored.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from app.modules.participations.domain.entities import ReliabilitySample

RELIABILITY_WINDOW = 10  # the latest counted samples
RELIABILITY_MINIMUM_SAMPLES = 5
RELIABILITY_THRESHOLD_PERCENT = 50


@dataclass(frozen=True)
class ReliabilityScore:
    percent: int | None  # None before RELIABILITY_MINIMUM_SAMPLES counted samples
    counted: int
    attended: int


def score_reliability(latest_counted: Sequence[ReliabilitySample]) -> ReliabilityScore:
    """Score the latest counted samples, newest first; only the first RELIABILITY_WINDOW count.
    The percent rounds half up: 5 of 8 attended is 63, not 62."""
    window = latest_counted[:RELIABILITY_WINDOW]
    counted = len(window)
    attended = sum(1 for sample in window if sample.attended)
    if counted < RELIABILITY_MINIMUM_SAMPLES:
        return ReliabilityScore(percent=None, counted=counted, attended=attended)
    percent = (200 * attended + counted) // (2 * counted)
    return ReliabilityScore(percent=percent, counted=counted, attended=attended)


class ReliabilityAction(StrEnum):
    NONE = "none"
    APPLY = "apply"  # AutomatedDecisionService.record_applied
    RECOVER = "recover"  # AutomatedDecisionService.report_metric_recovered


def decide_reliability_action(
    score: ReliabilityScore, active_automated_decision_id: UUID | None
) -> ReliabilityAction:
    """What the recalculation reports to reports (AD-17). It never lifts by itself: below the
    threshold with no active automated restriction → apply; at or above it with one → recover.
    A moderator restriction is not this module's to report on."""
    if score.percent is None:
        return ReliabilityAction.NONE
    below = score.percent < RELIABILITY_THRESHOLD_PERCENT
    if below and active_automated_decision_id is None:
        return ReliabilityAction.APPLY
    if not below and active_automated_decision_id is not None:
        return ReliabilityAction.RECOVER
    return ReliabilityAction.NONE
