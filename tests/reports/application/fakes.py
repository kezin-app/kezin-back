"""In-memory doubles of reports ports for the application tests."""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from uuid import UUID

from app.common.events.envelope import DomainEvent
from app.modules.reports.domain.entities import ModerationActionRecord, NewModerationAction
from app.modules.reports.domain.enums import ActionType


class FakeOutbox:
    def __init__(self) -> None:
        self.events: list[DomainEvent] = []

    async def emit(self, event: DomainEvent) -> None:
        self.events.append(event)

    def names(self) -> list[str]:
        return [event.name for event in self.events]


class FakeSession:
    """`begin_nested` as an async context manager; an exception passes through it."""

    def begin_nested(self) -> FakeSession:
        return self

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


def record_of(action: NewModerationAction, *, is_reverted: bool = False) -> ModerationActionRecord:
    return ModerationActionRecord(
        id=action.id,
        case_id=action.case_id,
        group_id=action.group_id,
        actor_kind=action.actor_kind,
        action_type=action.action_type,
        restriction_kind=action.restriction_kind,
        target_type=action.target_type,
        target_id=action.target_id,
        subject_user_id=action.subject_user_id,
        rule_code=action.rule_code,
        severity=action.severity,
        is_interim=action.is_interim,
        is_suspected_minor=action.is_suspected_minor,
        expected_target_state=action.expected_target_state,
        review_round=action.review_round,
        starts_at=action.starts_at,
        ends_at=action.ends_at,
        appeal_until=action.appeal_until,
        age_check_due_at=action.age_check_due_at,
        age_check_outcome=None,
        applied_emitted_at=action.applied_emitted_at,
        ended_emitted_at=None,
        is_reverted=is_reverted,
        created_at=action.created_at,
    )


@dataclass
class FakeActions:
    cases: set[UUID] = field(default_factory=set)
    rows: dict[UUID, ModerationActionRecord] = field(default_factory=dict)
    added: list[NewModerationAction] = field(default_factory=list)
    failing: set[UUID] = field(default_factory=set)

    async def case_exists(self, case_id: UUID) -> bool:
        return case_id in self.cases

    async def lock_action(self, action_id: UUID) -> ModerationActionRecord | None:
        if action_id in self.failing:
            raise RuntimeError("boom")
        return self.rows.get(action_id)

    async def add(self, action: NewModerationAction) -> None:
        self.added.append(action)
        self.rows[action.id] = record_of(action)
        if action.action_type is ActionType.RESTORE and action.reverts_action_id in self.rows:
            reverted = self.rows[action.reverts_action_id]
            self.rows[reverted.id] = replace(reverted, is_reverted=True)

    async def list_due_starts(self, now: datetime, limit: int) -> Sequence[UUID]:
        return [
            r.id for r in self.rows.values() if r.applied_emitted_at is None and not r.is_reverted
        ]

    async def list_due_ends(self, now: datetime, limit: int) -> Sequence[UUID]:
        return [
            r.id for r in self.rows.values() if r.ends_at is not None and r.ended_emitted_at is None
        ]

    async def list_due_age_checks(self, now: datetime, limit: int) -> Sequence[UUID]:
        return [
            r.id for r in self.rows.values() if r.is_suspected_minor and r.age_check_outcome is None
        ]

    async def mark_applied_emitted(self, action_id: UUID, at: datetime) -> None:
        self.rows[action_id] = replace(self.rows[action_id], applied_emitted_at=at)

    async def mark_ended_emitted(self, action_id: UUID, at: datetime) -> None:
        self.rows[action_id] = replace(self.rows[action_id], ended_emitted_at=at)

    async def expire_age_check(self, action_id: UUID, at: datetime) -> None:
        self.rows[action_id] = replace(self.rows[action_id], age_check_outcome="expired")
