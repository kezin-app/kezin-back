from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.notifications.domain.rules.check_off import (
    FireVerdict,
    check_off_source_id,
    judge_schedule,
)

END = datetime(2026, 12, 6, 15, 0, tzinfo=UTC)


def test_a_published_event_that_still_ends_at_the_scheduled_time_is_checked() -> None:
    assert judge_schedule("published", fire_at=END, end_at=END) is FireVerdict.CHECK


def test_an_end_moved_later_rearms_and_an_end_moved_earlier_is_skipped() -> None:
    later = END + timedelta(hours=1)
    assert judge_schedule("published", fire_at=END, end_at=later) is FireVerdict.REARM
    assert judge_schedule("published", fire_at=END, end_at=END - timedelta(hours=1)) is (
        FireVerdict.SKIP
    )


@pytest.mark.parametrize(
    "state", [None, "draft", "under_review", "hidden", "cancelled", "completed"]
)
def test_an_event_that_is_not_published_is_skipped(state: str | None) -> None:
    assert judge_schedule(state, fire_at=END, end_at=END) is FireVerdict.SKIP


def test_a_missing_event_is_skipped() -> None:
    assert judge_schedule(None, fire_at=END, end_at=None) is FireVerdict.SKIP


def test_the_source_id_is_stable_per_event() -> None:
    event_id = uuid4()
    assert check_off_source_id(event_id) == check_off_source_id(event_id)
    assert check_off_source_id(event_id) != check_off_source_id(uuid4())
