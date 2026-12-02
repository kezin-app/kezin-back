"""Erasure and legal holds of images (BRQ-02 S5.3, A8; AD-4; adversary F9).

An image listed in `held_scopes` of `users.user.deleted` keeps its file. The marker is
`retain_until` set to a far-future value: every purge already refuses a retained file, so no
purge needs a second rule, and `users.legal_hold.released` clears exactly that marker.
"""

from datetime import UTC, datetime
from typing import Final

HELD_MODULE: Final = "media"
HELD_RETAIN_UNTIL: Final = datetime(9999, 12, 31, tzinfo=UTC)


def is_hold_marker(retain_until: datetime | None) -> bool:
    return retain_until == HELD_RETAIN_UNTIL


def is_retained(retain_until: datetime | None, now: datetime) -> bool:
    """Retained while `retain_until` is in the future (the hold marker included)."""
    return retain_until is not None and retain_until > now
