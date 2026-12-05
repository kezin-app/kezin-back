from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.modules.plans.domain.enums import (
    PlanItemRelation,
    PlanItemRole,
    ReminderKind,
    ReminderStatus,
)


@dataclass(frozen=True)
class PlanItem:
    """One My events row, keyed by (user_id, event_id, role) (`plans.md` §2). `start_at` and
    `end_at` come from `EventReader`, never from a payload copy; `source_aggregate_seq` is the
    envelope `aggregate_seq` of the last applied source event (AD-4)."""

    id: UUID
    user_id: UUID
    event_id: UUID
    role: PlanItemRole
    relation: PlanItemRelation
    participation_id: UUID | None
    start_at: datetime
    end_at: datetime
    cancelled_at: datetime | None
    source_aggregate_seq: int
    updated_at: datetime


@dataclass(frozen=True)
class PlanReminder:
    """One r24 or r2 reminder of a going participant (`plans.md` §2, §3)."""

    id: UUID
    user_id: UUID
    event_id: UUID
    kind: ReminderKind
    fire_at: datetime
    status: ReminderStatus
    job_id: int | None
    rescheduled_at: datetime | None
    sent_at: datetime | None
    cancelled_at: datetime | None
    created_at: datetime
