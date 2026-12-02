"""When a private link can be used (invitations.md §2; BRQ-07 R3, R11, AC15; D-I2, D-I3).

Pure: the caller reads the clock once and the live event state through `EventReader`.
"""

from datetime import datetime
from enum import StrEnum

from app.modules.invitations.domain.enums import ExpiredReason, PrivateLinkStatus

# Event states in which a link is frozen: it stays `active` and is refused, and it works again
# after a resume (D-I2, AD-16).
FROZEN_EVENT_STATES = frozenset({"draft", "under_review", "hidden"})


class LinkVerdict(StrEnum):
    USABLE = "usable"
    # Refused with PRIVATE_LINK_INVALID and no write.
    FROZEN = "frozen"
    INACTIVE = "inactive"
    # Refused, and the link is moved to `expired` with the matching reason (lazy expiry).
    EXPIRE_EXPIRES_AT = "expire_expires_at"
    EXPIRE_EVENT_STARTED = "expire_event_started"
    EXPIRE_MAX_USES = "expire_max_uses"

    @property
    def expired_reason(self) -> ExpiredReason | None:
        return _REASONS.get(self)


_REASONS = {
    LinkVerdict.EXPIRE_EXPIRES_AT: ExpiredReason.EXPIRES_AT,
    LinkVerdict.EXPIRE_EVENT_STARTED: ExpiredReason.EVENT_STARTED,
    LinkVerdict.EXPIRE_MAX_USES: ExpiredReason.MAX_USES,
}


def judge_link(
    *,
    status: PrivateLinkStatus,
    expires_at: datetime | None,
    max_uses: int | None,
    uses_count: int,
    event_start_at: datetime,
    event_state: str,
    now: datetime,
) -> LinkVerdict:
    """Valid when `status = active`, `now < min(expires_at, event start)`, the uses are not
    exhausted and the live event state is `published`."""
    if status is not PrivateLinkStatus.ACTIVE:
        return LinkVerdict.INACTIVE
    if event_state in FROZEN_EVENT_STATES:
        return LinkVerdict.FROZEN
    if event_state == "cancelled":
        return LinkVerdict.INACTIVE
    if event_state == "completed":
        return LinkVerdict.EXPIRE_EVENT_STARTED
    if expires_at is not None and now >= expires_at:
        return LinkVerdict.EXPIRE_EXPIRES_AT
    if now >= event_start_at:
        return LinkVerdict.EXPIRE_EVENT_STARTED
    if max_uses is not None and uses_count >= max_uses:
        return LinkVerdict.EXPIRE_MAX_USES
    return LinkVerdict.USABLE


def is_cancelled_variant(status: PrivateLinkStatus, expired_reason: ExpiredReason | None) -> bool:
    """A link active when its event was cancelled answers with the cancelled variant (D-I3)."""
    return status is PrivateLinkStatus.EXPIRED and expired_reason is ExpiredReason.EVENT_CANCELLED
