from datetime import UTC, datetime

from app.modules.invitations.domain.rules.daily_quota import (
    exceeds_limit,
    next_reset,
    remaining,
    sender_local_date,
)


def test_the_day_is_the_almaty_day() -> None:
    late_utc = datetime(2026, 12, 1, 19, 30, tzinfo=UTC)  # 00:30 on 2 December in Almaty (UTC+5)

    assert sender_local_date(late_utc).isoformat() == "2026-12-02"
    assert next_reset(late_utc) == datetime(2026, 12, 2, 19, 0, tzinfo=UTC)


def test_a_batch_is_refused_whole_when_it_does_not_fit() -> None:
    assert not exceeds_limit(sent_today=25, batch_size=5)
    assert exceeds_limit(sent_today=25, batch_size=6)
    assert remaining(35) == 0
