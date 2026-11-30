from datetime import UTC, datetime

import pytest

from app.modules.reports.domain.rules.case_number import (
    CASE_NUMBER_PATTERN,
    case_number_year,
    format_case_number,
)


def test_the_format_is_kz_year_and_six_digits() -> None:
    number = format_case_number(2026, 42)

    assert number == "KZ-2026-000042"
    assert CASE_NUMBER_PATTERN.match(number)
    assert len(number) == 14


@pytest.mark.parametrize("value", [0, 1_000_000, -1])
def test_a_counter_value_out_of_range_is_refused(value: int) -> None:
    with pytest.raises(ValueError, match="out of range"):
        format_case_number(2026, value)


def test_the_year_is_the_almaty_year() -> None:
    # 2026-12-31 20:00 UTC is already 2027-01-01 01:00 in Almaty (UTC+5).
    assert case_number_year(datetime(2026, 12, 31, 20, 0, tzinfo=UTC)) == 2027
    assert case_number_year(datetime(2026, 12, 31, 18, 59, tzinfo=UTC)) == 2026
