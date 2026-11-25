"""Log masking shared by the dev fakes (`logging.mdc`)."""

import re

# A digit sequence, possibly written with separators: `482 913`, `+7 701 123 45 67`,
# `8 (701) 123-45-67`.
_DIGIT_SEQUENCE = re.compile(r"\d(?:[\s()\-]*\d)*")
_MASKED_MIN_DIGITS = 4
_VISIBLE_PHONE_DIGITS = 4
_PHONE_DIGITS_SHOWING_A_TAIL = 9


def mask_phone_number(phone_number: str) -> str:
    """Show the last 4 digits only of a number longer than 8 digits: `+77011234567` → `…4567`."""
    digits = "".join(character for character in phone_number if character.isdigit())
    if len(digits) < _PHONE_DIGITS_SHOWING_A_TAIL:
        return "…"
    return f"…{digits[-_VISIBLE_PHONE_DIGITS:]}"


def _mask_sequence(match: re.Match[str]) -> str:
    sequence = match.group()
    if sum(character.isdigit() for character in sequence) < _MASKED_MIN_DIGITS:
        return sequence
    return re.sub(r"\d", "*", sequence)


def mask_digit_runs(text: str) -> str:
    """Replace every digit of a sequence of 4 or more digits (codes, phone numbers) with `*`.

    Spaces, dashes and parentheses between digits do not split a sequence.
    """
    return _DIGIT_SEQUENCE.sub(_mask_sequence, text)
