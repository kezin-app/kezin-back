from datetime import UTC, datetime, timedelta

from app.modules.analytics.infrastructure.integrations.memory_batch_rate_gate import (
    MemoryBatchRateGate,
)

T0 = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
WINDOW = timedelta(minutes=1)


def test_the_61st_batch_within_a_minute_is_refused_until_the_oldest_expires() -> None:
    gate = MemoryBatchRateGate(limit=60, window=WINDOW)
    for second in range(60):
        assert gate.admit("203.0.113.7", T0 + timedelta(seconds=second / 2)) is None

    assert gate.admit("203.0.113.7", T0 + timedelta(seconds=40)) == T0 + WINDOW
    assert gate.admit("203.0.113.7", T0 + WINDOW) is None


def test_addresses_are_counted_separately() -> None:
    gate = MemoryBatchRateGate(limit=1, window=WINDOW)

    assert gate.admit("203.0.113.7", T0) is None
    assert gate.admit("203.0.113.8", T0) is None
    assert gate.admit("203.0.113.7", T0) is not None


def test_a_refused_batch_is_not_counted() -> None:
    gate = MemoryBatchRateGate(limit=1, window=WINDOW)
    gate.admit("a", T0)
    gate.admit("a", T0 + timedelta(seconds=30))

    assert gate.admit("a", T0 + timedelta(seconds=61)) is None


def test_expired_addresses_are_forgotten() -> None:
    gate = MemoryBatchRateGate(limit=60, window=WINDOW)
    gate.admit("203.0.113.7", T0)
    gate.admit("203.0.113.8", T0 + timedelta(seconds=90))

    assert list(gate._seen) == ["203.0.113.8"]
