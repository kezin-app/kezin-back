"""Argument handling of the first-super-admin command (admin foundation story 13-5)."""

import pytest

from tool.local.create_first_super_admin import (
    DEFAULT_DISPLAY_NAME,
    parse_arguments,
    seeds_from_arguments,
)


def _seeds(*argv: str) -> list:
    return seeds_from_arguments(parse_arguments(argv))


def test_one_super_admin_with_a_normalized_email_and_the_default_name() -> None:
    (seed,) = _seeds("--email", " Founder@Example.com ")

    assert (seed.email, seed.display_name, seed.is_emergency) == (
        "founder@example.com",
        DEFAULT_DISPLAY_NAME,
        False,
    )


def test_the_emergency_account_is_a_second_seed() -> None:
    founder, emergency = _seeds(
        "--email", "founder@example.com", "--emergency-email", "trusted@example.com"
    )

    assert (founder.is_emergency, emergency.is_emergency) == (False, True)
    assert emergency.email == "trusted@example.com"


@pytest.mark.parametrize(
    "argv",
    [
        ["--email", "not-an-email"],
        ["--email", "founder@example.com", "--display-name", "A"],
        ["--email", "founder@example.com", "--display-name", "x" * 41],
        ["--email", "founder@example.com", "--emergency-email", "FOUNDER@example.com"],
        ["--email", "founder@example.com", "--emergency-email", "bad"],
    ],
)
def test_invalid_arguments_are_refused(argv: list[str]) -> None:
    with pytest.raises(ValueError):
        _seeds(*argv)
