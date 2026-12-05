"""The reliability formula and the recalculation rule (BRQ-02 S3, R4; BRQ-05 R10; BRQ-11 A10)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.modules.participations.domain.entities import ReliabilitySample
from app.modules.participations.domain.rules.reliability import (
    ReliabilityAction,
    decide_reliability_action,
    score_reliability,
)

START = datetime(2026, 12, 1, 18, tzinfo=UTC)


def _samples(*attended: bool) -> list[ReliabilitySample]:
    return [
        ReliabilitySample(event_id=uuid4(), event_start_at=START - timedelta(days=i), attended=a)
        for i, a in enumerate(attended)
    ]


def test_no_percent_before_five_counted_samples() -> None:
    score = score_reliability(_samples(False, False, False, False))

    assert (score.percent, score.counted, score.attended) == (None, 4, 0)


def test_only_the_latest_ten_count() -> None:
    score = score_reliability(_samples(*([True] * 10), False, False))

    assert (score.percent, score.counted, score.attended) == (100, 10, 10)


def test_the_percent_rounds_half_up() -> None:
    assert score_reliability(_samples(*([True] * 5), False, False, False)).percent == 63
    assert score_reliability(_samples(True, True, False, False, False, False)).percent == 33


def test_below_threshold_without_an_automated_restriction_applies() -> None:
    score = score_reliability(_samples(True, True, False, False, False))

    assert decide_reliability_action(score, None) is ReliabilityAction.APPLY
    assert decide_reliability_action(score, uuid4()) is ReliabilityAction.NONE


def test_threshold_or_above_with_an_automated_restriction_recovers() -> None:
    score = score_reliability(_samples(True, True, True, False, False, False))

    assert score.percent == 50
    assert decide_reliability_action(score, uuid4()) is ReliabilityAction.RECOVER
    assert decide_reliability_action(score, None) is ReliabilityAction.NONE


def test_too_few_samples_never_acts() -> None:
    score = score_reliability(_samples(False, False))

    assert decide_reliability_action(score, None) is ReliabilityAction.NONE
    assert decide_reliability_action(score, uuid4()) is ReliabilityAction.NONE
