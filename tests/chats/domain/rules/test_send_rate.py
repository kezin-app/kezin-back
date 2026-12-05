from datetime import UTC, datetime, timedelta

from app.modules.chats.domain.rules.send_rate import fallback_retry_at

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
WINDOW = timedelta(minutes=1)


def _times(count: int) -> list[datetime]:
    return [NOW - timedelta(seconds=55 - index) for index in range(count)]


def test_fewer_than_the_limit_lets_one_more_message_through() -> None:
    assert fallback_retry_at(_times(9), limit=10, window=WINDOW) is None
    assert fallback_retry_at([], limit=10, window=WINDOW) is None


def test_a_full_window_answers_when_the_oldest_counted_message_leaves_it() -> None:
    times = _times(10)
    assert fallback_retry_at(times, limit=10, window=WINDOW) == times[0] + WINDOW


def test_more_than_the_limit_counts_from_the_tenth_most_recent() -> None:
    times = _times(12)
    assert fallback_retry_at(times, limit=10, window=WINDOW) == times[2] + WINDOW
