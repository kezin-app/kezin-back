"""When the two timed jobs fire (attendances.md §7; BRQ-06 R11, S4 step 1)."""

from datetime import UTC, datetime, timedelta, timezone

from app.modules.attendances.domain.rules.recording_schedule import (
    author_record_at,
    author_record_due,
    evaluation_at,
    evaluation_due,
)

ALMATY = timezone(timedelta(hours=5))


def test_the_author_record_fires_at_the_start_in_utc() -> None:
    start = datetime(2027, 3, 1, 20, 0, tzinfo=ALMATY)

    assert author_record_at(start) == datetime(2027, 3, 1, 15, 0, tzinfo=UTC)
    assert author_record_at(start).tzinfo is UTC


def test_the_evaluation_fires_24_hours_after_the_end_in_utc() -> None:
    end = datetime(2027, 3, 1, 23, 30, tzinfo=ALMATY)

    assert evaluation_at(end) == datetime(2027, 3, 2, 18, 30, tzinfo=UTC)
    assert evaluation_at(end).tzinfo is UTC


def test_a_run_is_due_from_its_fire_time_on() -> None:
    start = datetime(2027, 3, 1, 20, 0, tzinfo=ALMATY)
    second = timedelta(seconds=1)

    assert not author_record_due(start, author_record_at(start) - second)
    assert author_record_due(start, author_record_at(start))
    assert not evaluation_due(start, evaluation_at(start) - second)
    assert evaluation_due(start, evaluation_at(start))
