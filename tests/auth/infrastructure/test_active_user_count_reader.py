import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.infrastructure.active_user_count_reader import AuthActiveUserCountReader

# 09:30 UTC on 2026-11-25 is the same day in Almaty; the oldest kept day is 2026-10-21.
NOW = datetime(2026, 11, 25, 9, 30, tzinfo=UTC)
OLDEST_KEPT = date(2026, 10, 21)


def _reader() -> AuthActiveUserCountReader:
    return AuthActiveUserCountReader(cast(AsyncSession, object()), clock=lambda: NOW)


def test_a_day_outside_the_purge_window_is_refused() -> None:
    with pytest.raises(ValueError, match="35-day activity window.*2026-10-21"):
        asyncio.run(_reader().count_kz_active_users(OLDEST_KEPT - timedelta(days=1)))


@pytest.mark.parametrize("month", ["2026-10", "2026-09"])
def test_a_month_starting_outside_the_purge_window_is_refused(month: str) -> None:
    with pytest.raises(ValueError, match="35-day activity window"):
        asyncio.run(_reader().count_kz_active_users_in_month(month))
