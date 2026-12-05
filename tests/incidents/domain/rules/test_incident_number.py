from datetime import UTC, datetime

import pytest

from app.modules.incidents.domain.rules.incident_number import incident_number, numbering_year


def test_the_number_has_three_digits() -> None:
    assert incident_number(2026, 1) == "INC-2026-001"
    assert incident_number(2026, 42) == "INC-2026-042"
    assert incident_number(2026, 999) == "INC-2026-999"


@pytest.mark.parametrize("sequence", [0, 1000])
def test_a_sequence_outside_one_to_999_is_refused(sequence: int) -> None:
    with pytest.raises(ValueError):
        incident_number(2026, sequence)


def test_the_year_is_the_almaty_year_of_the_registration() -> None:
    # 31 December 19:30 UTC is already 1 January in Almaty (UTC+5).
    assert numbering_year(datetime(2026, 12, 31, 19, 30, tzinfo=UTC)) == 2027
    assert numbering_year(datetime(2026, 12, 31, 18, 59, tzinfo=UTC)) == 2026
