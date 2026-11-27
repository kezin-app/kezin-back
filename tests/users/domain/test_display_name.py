import pytest

from app.modules.users.domain.rules.display_name import normalize_display_name


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Aigerim  ", "Aigerim"),
        ("Al", "Al"),
        ("x" * 40, "x" * 40),
        ("  " + "x" * 40 + "  ", "x" * 40),
        ("Asel Nurlanovna", "Asel Nurlanovna"),
    ],
)
def test_a_name_of_2_to_40_characters_after_the_trim_is_kept_trimmed(
    raw: str, expected: str
) -> None:
    assert normalize_display_name(raw) == expected


@pytest.mark.parametrize("raw", [" A ", "A", "   ", "x" * 41])
def test_a_name_outside_2_to_40_characters_after_the_trim_is_refused(raw: str) -> None:
    assert normalize_display_name(raw) is None
