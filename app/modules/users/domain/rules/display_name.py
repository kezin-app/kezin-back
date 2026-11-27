"""Display names (BRQ-01 R11; users.md §2.1): trimmed, then 2-40 characters."""

from typing import Final

DISPLAY_NAME_MIN_LENGTH: Final = 2
DISPLAY_NAME_MAX_LENGTH: Final = 40


def normalize_display_name(raw: str) -> str | None:
    """The trimmed name, or `None` when it is not 2-40 characters after the trim."""
    name = raw.strip()
    if not DISPLAY_NAME_MIN_LENGTH <= len(name) <= DISPLAY_NAME_MAX_LENGTH:
        return None
    return name
