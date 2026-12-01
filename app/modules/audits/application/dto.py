from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class StaffSignedIn:
    """`auth.staff.signed_in` v1 (`_events.md`)."""

    outbox_id: UUID
    user_id: UUID
    session_id: UUID
    is_emergency: bool
    at: datetime


@dataclass(frozen=True, slots=True)
class StaffLocked:
    """`auth.staff.locked` v1 (`_events.md`)."""

    outbox_id: UUID
    user_id: UUID
    locked_until: datetime
    at: datetime


@dataclass(frozen=True, slots=True)
class SystemModerationAction:
    """The fields of a system `reports.moderation_action.applied` v3 that the entry keeps."""

    outbox_id: UUID
    action_id: UUID
    case_id: UUID | None
    action_type: str
    target_type: str
    target_id: UUID
    rule_code: str | None
    severity: str
    occurred_at: datetime
