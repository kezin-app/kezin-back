from datetime import UTC, datetime

from app.modules.incidents.domain.rules.notice_retention import recipients_erasable_closed_before


def test_the_cutoff_is_the_same_moment_12_months_earlier() -> None:
    now = datetime(2026, 12, 5, 22, 45, tzinfo=UTC)
    assert recipients_erasable_closed_before(now) == datetime(2025, 12, 5, 22, 45, tzinfo=UTC)


def test_the_cutoff_crosses_the_year_from_january() -> None:
    now = datetime(2027, 1, 31, 3, 0, tzinfo=UTC)
    assert recipients_erasable_closed_before(now) == datetime(2026, 1, 31, 3, 0, tzinfo=UTC)


def test_29_february_maps_to_28_february() -> None:
    now = datetime(2028, 2, 29, 12, 0, tzinfo=UTC)
    assert recipients_erasable_closed_before(now) == datetime(2027, 2, 28, 12, 0, tzinfo=UTC)
