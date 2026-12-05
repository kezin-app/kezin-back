import pytest

from app.modules.attendances.domain.rules.correction_reason import correction_reason


@pytest.mark.parametrize("raw", [None, "", "   ", "abcd", " abcd ", "x" * 501])
def test_a_missing_blank_short_or_long_reason_has_no_stored_value(raw: str | None) -> None:
    assert correction_reason(raw) is None


@pytest.mark.parametrize(
    ("raw", "stored"), [("abcde", "abcde"), ("  Seen at the door \n", "Seen at the door")]
)
def test_the_reason_is_stored_trimmed(raw: str, stored: str) -> None:
    assert correction_reason(raw) == stored


def test_500_characters_after_trimming_are_allowed() -> None:
    assert correction_reason(" " + "y" * 500 + " ") == "y" * 500
