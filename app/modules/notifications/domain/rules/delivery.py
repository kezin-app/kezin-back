"""Push delivery rules (BRQ-10 A1, A5; `notifications.md` §2 "Retries", §3; Decision D-20).

A device gets the first try and up to 3 retries at +1, +4 and +10 minutes from the first try;
a fourth failed attempt is `abandoned`. The notification is `delivered` once one device accepted
it, `sending` while a retry is due, and `not_delivered` with a reason otherwise.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from app.modules.notifications.domain.enums import (
    AttemptStatus,
    DeliveryStatus,
    NotDeliveredReason,
)

DISPATCH_JOB_NAME: Final = "notifications.dispatch"
RETRY_DELIVERIES_JOB_NAME: Final = "notifications.retry_deliveries"
RELEASE_QUIET_HOURS_JOB_NAME: Final = "notifications.release_quiet_hours"
PURGE_EXPIRED_JOB_NAME: Final = "notifications.purge_expired"
# Dispatch arg: the session whose device the push skips (story 20-7, N13).
EXCLUDED_SESSION_ARG: Final = "excluded_session_id"

RETRY_DELAYS: Final = (timedelta(minutes=1), timedelta(minutes=4), timedelta(minutes=10))
MAX_ATTEMPTS: Final = len(RETRY_DELAYS) + 1
RETENTION: Final = timedelta(days=30)


@dataclass(frozen=True, slots=True)
class DeliveryOutcome:
    status: DeliveryStatus
    reason: NotDeliveredReason | None = None


def dispatch_queueing_lock(notification_id: UUID, version: datetime) -> str:
    """One request per notification version: a merged N4 is a new version (outbox-jobs.md)."""
    return f"{DISPATCH_JOB_NAME}:{notification_id}:{version.timestamp():.6f}"


def next_attempt_at(first_try_at: datetime, attempt_count: int) -> datetime | None:
    """When the next retry is due after `attempt_count` failed attempts; None to abandon."""
    if attempt_count < 1 or attempt_count >= MAX_ATTEMPTS:
        return None
    return first_try_at + RETRY_DELAYS[attempt_count - 1]


def outcome_without_device(*, has_tokens: bool) -> DeliveryOutcome:
    """No device can receive the push: none registered, or every one has permission denied."""
    reason = NotDeliveredReason.PERMISSION_OFF if has_tokens else NotDeliveredReason.NO_TOKEN
    return DeliveryOutcome(DeliveryStatus.NOT_DELIVERED, reason)


def outcome_of_attempts(statuses: Collection[AttemptStatus]) -> DeliveryOutcome:
    """The notification state from its remaining deliveries. A delivery of a token deleted as
    invalid is gone with the token, so no delivery at all means every token was invalid."""
    if AttemptStatus.SENT in statuses:
        return DeliveryOutcome(DeliveryStatus.DELIVERED)
    if AttemptStatus.FAILED in statuses or AttemptStatus.PENDING in statuses:
        return DeliveryOutcome(DeliveryStatus.SENDING)
    if AttemptStatus.ABANDONED in statuses:
        return DeliveryOutcome(DeliveryStatus.NOT_DELIVERED, NotDeliveredReason.RETRIES_EXHAUSTED)
    return DeliveryOutcome(DeliveryStatus.NOT_DELIVERED, NotDeliveredReason.INVALID_TOKEN)
