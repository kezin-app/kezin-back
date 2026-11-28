"""Whether a deletion's hold took effect (users.md §2.1a; retro X5)."""

from app.modules.users.domain.entities import AccountStatusChange
from app.modules.users.domain.enums import UserStatus


def deletion_hold_took_effect(change: AccountStatusChange | None) -> bool:
    """A deletion hold must derive `deletion_requested`; without that status change no session
    was revoked, and the caller must roll back instead of committing."""
    return change is not None and change.derived.status is UserStatus.DELETION_REQUESTED
