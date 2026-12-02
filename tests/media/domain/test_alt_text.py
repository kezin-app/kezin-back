import pytest

from app.modules.media.domain.rules.alt_text import is_valid_alt_text, normalize_alt_text


@pytest.mark.parametrize(
    ("value", "expected"),
    [("  A face  ", "A face"), ("", None), ("   ", None), (None, None), ("x", "x")],
)
def test_alt_text_is_trimmed_and_empty_clears(value: str | None, expected: str | None) -> None:
    assert normalize_alt_text(value) == expected


def test_the_limit_is_120_characters_after_trimming() -> None:
    assert is_valid_alt_text("a" * 120)
    assert is_valid_alt_text(" " + "a" * 120 + " ")
    assert not is_valid_alt_text("a" * 121)
    assert is_valid_alt_text(None)
