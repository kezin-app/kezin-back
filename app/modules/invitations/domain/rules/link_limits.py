"""The limits of a private link and the preconditions of creating one (BRQ-07 R11, AC6, AC15)."""

from datetime import datetime

from app.modules.invitations.domain.exceptions import (
    EventAlreadyStartedError,
    EventNotInvitableError,
    PrivateLinkExpiryInvalidError,
    PrivateLinkMaxUsesBelowUsesError,
)

PUBLISHED = "published"


def ensure_event_invitable(*, event_state: str, event_start_at: datetime, now: datetime) -> None:
    """A link or an invitation needs a Published event that has not started."""
    if event_state != PUBLISHED:
        raise EventNotInvitableError
    if now >= event_start_at:
        raise EventAlreadyStartedError


def validate_expiry(
    *, expires_at: datetime | None, event_start_at: datetime, now: datetime
) -> None:
    """An expiry date is in the future and before the event start; `None` means no date."""
    if expires_at is not None and not now < expires_at < event_start_at:
        raise PrivateLinkExpiryInvalidError


def validate_max_uses(*, max_uses: int | None, uses_count: int) -> None:
    """A use limit never goes below the uses already counted; `None` means no limit."""
    if max_uses is not None and max_uses < uses_count:
        raise PrivateLinkMaxUsesBelowUsesError


def valid_until(*, expires_at: datetime | None, event_start_at: datetime) -> datetime:
    """The effective end of a link: the earlier of its expiry and the event start."""
    return event_start_at if expires_at is None else min(expires_at, event_start_at)
