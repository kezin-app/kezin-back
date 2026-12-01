import math
from datetime import UTC, datetime
from uuid import UUID

import pytest

from app.common.events.json_safe import InvalidPayloadError
from app.modules.audits.domain.rules.entry_details import mask_phone_numbers, prepare_details


def test_an_e164_phone_number_is_masked_to_its_last_four_digits() -> None:
    assert mask_phone_numbers("+77011234567") == "+7******4567"
    assert mask_phone_numbers("call +77011234567 now") == "call +7******4567 now"


def test_short_numbers_and_plain_text_are_kept() -> None:
    assert mask_phone_numbers("+12345") == "+12345"
    assert mask_phone_numbers("order 77011234567") == "order 77011234567"


def test_masking_reaches_nested_values_and_counts_each_number() -> None:
    prepared = prepare_details(
        {"before": {"phone": "+77011234567"}, "list": ["+77021234567 and +77031234567", "ok"]}
    )

    assert prepared.details == {
        "before": {"phone": "+7******4567"},
        "list": ["+7******4567 and +7******4567", "ok"],
    }
    assert prepared.masked_phone_count == 3


def test_details_without_a_phone_are_unchanged_and_count_zero() -> None:
    prepared = prepare_details({"status": "banned", "days": 3, "flag": True, "none": None})

    assert prepared.details == {"status": "banned", "days": 3, "flag": True, "none": None}
    assert prepared.masked_phone_count == 0


def test_ids_and_times_are_stored_as_text() -> None:
    prepared = prepare_details(
        {
            "id": UUID("00000000-0000-4000-8000-000000000001"),
            "at": datetime(2026, 11, 30, 5, 0, tzinfo=UTC),
        }
    )

    assert prepared.details == {
        "id": "00000000-0000-4000-8000-000000000001",
        "at": "2026-11-30T05:00:00+00:00",
    }


def test_a_float_is_refused_because_it_may_not_read_back_unchanged() -> None:
    with pytest.raises(ValueError, match="float"):
        prepare_details({"ratio": 0.5})


@pytest.mark.parametrize("value", [object(), math.nan, {1: "x"}, b"bytes"])
def test_a_value_json_cannot_hold_is_a_programming_error(value: object) -> None:
    with pytest.raises((ValueError, InvalidPayloadError)):
        prepare_details({"key": value})


def test_a_digit_run_longer_than_a_phone_number_is_left_alone() -> None:
    assert mask_phone_numbers("+1234567890123456") == "+1234567890123456"
