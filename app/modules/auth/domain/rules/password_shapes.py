"""Obviously common password shapes, refused without a list lookup (BRQ-13 4.3, D-39): blank,
one character or a short unit repeated, and straight keyboard, number or alphabet runs. Pure and
offline; the common and breached list is checked separately."""

from typing import Final

MAX_REPEATED_UNIT: Final = 6
MIN_RUN: Final = 4

_STRAIGHT_SEQUENCES: Final = (
    "1234567890",
    "!@#$%^&*()",
    "abcdefghijklmnopqrstuvwxyz",
    "qwertyuiopasdfghjklzxcvbnm",
    "1qaz2wsx3edc4rfv5tgb6yhn7ujm8ik9ol0p",
    "qazwsxedcrfvtgbyhnujmikolp",
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
    "йцукенгшщзхъ",
    "фывапролджэ",
    "ячсмитьбю",
)
# Every sequence forwards and backwards, doubled so that a run may wrap around ("890123").
_RUN_SOURCES: Final = tuple(
    direction * 2 for sequence in _STRAIGHT_SEQUENCES for direction in (sequence, sequence[::-1])
)


def is_obvious_password(password: str) -> bool:
    """Blank, a repeated unit of up to six characters, or nothing but runs of four or more
    neighbouring keys, digits, letters or one repeated character. Punctuation around such a
    password does not make it less obvious."""
    text = password.casefold()
    if not text.strip():
        return True
    core = _without_outer_punctuation(text)
    return any(
        _is_repeated_unit(candidate) or _is_only_runs(candidate)
        for candidate in (text, core)
        if candidate
    )


def _without_outer_punctuation(text: str) -> str:
    positions = [index for index, character in enumerate(text) if character.isalnum()]
    return text[positions[0] : positions[-1] + 1] if positions else ""


def _is_repeated_unit(text: str) -> bool:
    return any(
        len(text) >= 2 * period and text[period:] == text[:-period]
        for period in range(1, MAX_REPEATED_UNIT + 1)
    )


def _is_only_runs(text: str) -> bool:
    """True when the whole text splits into runs of at least `MIN_RUN` characters."""
    splits = [True] + [False] * len(text)
    for end in range(MIN_RUN, len(text) + 1):
        splits[end] = any(
            splits[start] and _is_run(text[start:end]) for start in range(end - MIN_RUN + 1)
        )
    return len(text) >= MIN_RUN and splits[-1]


def _is_run(part: str) -> bool:
    return len(set(part)) == 1 or any(part in source for source in _RUN_SOURCES)
