"""Which reports events become N10 / N11 and for whom (story 20-10; `notifications.md` §2 "N10
suppression (R7)", §6.2; BRQ-10 R1, R7, A10, AC11, AC14; BRQ-11 S4, S5, A1, R2; BRQ-07 A6;
BRQ-02 S3)."""

from collections.abc import Iterable
from typing import Final
from uuid import UUID

from app.modules.notifications.domain.enums import NotificationVariant

# `reports.case.created` and `.status_changed` kinds.
GUEST_COMPLAINT_KIND: Final = "guest_complaint"
ANSWERED_STATUS: Final = "answered"
INVITATION_TARGET: Final = "invitation"

# Moderation actions the subject is told about (N11, BRQ-11 S5). Left out: `approve_event` and
# `restore` restrict nobody; `decline_event` reaches the organizer as N8 "declined" with the rule
# (events); `lift_automated_decision` never emits `applied` and its lift has its own event.
N11_ACTION_TYPES: Final = frozenset(
    {
        "warn",
        "restrict",
        "suspend",
        "ban",
        "hide_profile_photo",
        "hide_content",
        "remove_content",
        "unpublish_event",
        "cancel_event",
    }
)


# Reverted measures that restrict the account: their notice says the restriction was lifted.
# Every other revertible measure is about a photo, a message or an event (BRQ-13 A10).
ACCOUNT_MEASURES: Final = frozenset({"suspend", "ban", "restrict"})


def reverted_action_variant(action_type: str) -> NotificationVariant:
    """`lifted` for an account measure, the neutral `reversed` for a content one."""
    if action_type in ACCOUNT_MEASURES:
        return NotificationVariant.LIFTED
    return NotificationVariant.REVERSED


def n10_status_variant(status: str) -> NotificationVariant:
    """A reasoned reply is `answered`; every other status change is `status_changed`."""
    if status == ANSWERED_STATUS:
        return NotificationVariant.ANSWERED
    return NotificationVariant.STATUS_CHANGED


def case_created_recipients(
    reporter_user_id: UUID | None, target_type: str, target_owner_user_id: UUID | None
) -> tuple[UUID, ...]:
    """N10 "received" goes to the reporter only. R7 guard: the owner of a reported invitation
    never gets an N10, even if a producer named them as the reporter."""
    if reporter_user_id is None:
        return ()
    if target_type == INVITATION_TARGET and reporter_user_id == target_owner_user_id:
        return ()
    return (reporter_user_id,)


def case_status_recipients(
    reporter_user_id: UUID | None, notify_subject_user_id: UUID | None
) -> tuple[UUID, ...]:
    """N10 to the reporter and to `notify_subject_user_id`, each once. The status event names no
    target, so the R7 guard is structural: no other id can reach the recipients."""
    return _distinct((reporter_user_id, notify_subject_user_id))


def sends_guest_email(kind: str, reporter_email: str | None) -> bool:
    """A guest complaint has no account: its status changes go by e-mail (BRQ-11 A1)."""
    return kind == GUEST_COMPLAINT_KIND and bool(reporter_email and reporter_email.strip())


def notifies_moderation_subject(action_type: str, subject_user_id: UUID | None) -> bool:
    return subject_user_id is not None and action_type in N11_ACTION_TYPES


def _distinct(user_ids: Iterable[UUID | None]) -> tuple[UUID, ...]:
    return tuple(dict.fromkeys(user_id for user_id in user_ids if user_id is not None))
