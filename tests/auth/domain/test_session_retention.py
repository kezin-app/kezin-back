from datetime import UTC, datetime, timedelta

import pytest

from app.modules.auth.domain.rules.session_retention import (
    ENDED_SESSION_RETENTION,
    ended_session_cutoff,
)


def test_cutoff_is_thirty_days_before_now() -> None:
    now = datetime(2026, 11, 25, 22, 0, tzinfo=UTC)

    assert ENDED_SESSION_RETENTION == timedelta(days=30)
    assert ended_session_cutoff(now) == datetime(2026, 10, 26, 22, 0, tzinfo=UTC)


def test_a_naive_time_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        ended_session_cutoff(datetime(2026, 11, 25, 22, 0))
