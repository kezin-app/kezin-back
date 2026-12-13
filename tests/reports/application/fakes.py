"""In-memory doubles of reports ports for the application tests."""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from uuid import UUID

from app.common.events.envelope import DomainEvent
from app.modules.reports.domain.entities import (
    AutomatedDecisionRecord,
    CaseToClose,
    ModerationActionRecord,
    NewAutomatedDecision,
    NewModerationAction,
)
from app.modules.reports.domain.enums import (
    ActionType,
    AppealOutcome,
    CaseStatus,
    CloseReason,
    LiftReason,
    TargetType,
)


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
    locked_images: list[tuple[TargetType, UUID]] = field(default_factory=list)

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

    async def lock_image(self, target_type: TargetType, target_id: UUID) -> None:
        self.locked_images.append((target_type, target_id))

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


# --- automated decisions ---


@dataclass
class FakeDecisions:
    """In-memory `AutomatedDecisionRepository`: one applied decision per user and type."""

    rows: dict[UUID, AutomatedDecisionRecord] = field(default_factory=dict)
    appeal: tuple[UUID, CaseStatus, AppealOutcome | None] | None = None
    failing: set[UUID] = field(default_factory=set)
    adds: int = 0

    async def find_applied(self, user_id: UUID, decision_type: str, subject_id: UUID | None):
        for row in self.rows.values():
            if row.status.value != "applied" or row.decision_type.value != decision_type:
                continue
            if decision_type == "event_auto_hide":
                if row.subject_id == subject_id:
                    return row
            elif row.user_id == user_id:
                return row
        return None

    async def add(self, decision: NewAutomatedDecision) -> bool:
        from app.modules.reports.domain.entities import AutomatedDecisionRecord
        from app.modules.reports.domain.enums import AutomatedDecisionStatus

        if await self.find_applied(
            decision.user_id, decision.decision_type.value, decision.subject_id
        ):
            return False
        self.adds += 1
        self.rows[decision.id] = AutomatedDecisionRecord(
            id=decision.id,
            user_id=decision.user_id,
            decision_type=decision.decision_type,
            subject_type=decision.subject_type,
            subject_id=decision.subject_id,
            subject_title=None,
            metric_name=decision.metric_name,
            metric_value=decision.metric_value,
            threshold=decision.threshold,
            unit=decision.unit,
            status=AutomatedDecisionStatus.APPLIED,
            applied_at=decision.applied_at,
            ends_at=decision.ends_at,
            lifted_at=None,
            lift_reason=None,
            appeal_case_id=None if self.appeal is None else self.appeal[0],
            appeal_case_status=None if self.appeal is None else self.appeal[1],
            appeal_outcome=None if self.appeal is None else self.appeal[2],
        )
        return True

    async def lock(self, decision_id: UUID):
        if decision_id in self.failing:
            raise RuntimeError("boom")
        return self.rows.get(decision_id)

    async def lift(self, decision_id: UUID, reason: LiftReason, at: datetime) -> None:
        from app.modules.reports.domain.enums import AutomatedDecisionStatus

        self.rows[decision_id] = replace(
            self.rows[decision_id],
            status=AutomatedDecisionStatus.LIFTED,
            lifted_at=at,
            lift_reason=reason.value,
        )

    async def list_expired(self, now: datetime, limit: int) -> Sequence[UUID]:
        return [
            r.id
            for r in self.rows.values()
            if r.status.value == "applied" and r.ends_at is not None and r.ends_at <= now
        ]

    async def get_for_user(self, user_id: UUID, decision_id: UUID):
        row = self.rows.get(decision_id)
        return row if row is not None and row.user_id == user_id else None

    async def get_active(self, user_id: UUID, decision_type: str):
        return await self.find_applied(user_id, decision_type, None)

    async def find_open_appeal(self, decision_id: UUID) -> UUID | None:
        if self.appeal is None or self.appeal[1].value == "closed":
            return None
        return self.appeal[0]


@dataclass
class FakeClosing:
    """In-memory `CaseClosingRepository` for the cases a test seeds."""

    cases: dict[UUID, CaseToClose] = field(default_factory=dict)
    closed: list[tuple[UUID, CloseReason, datetime, AppealOutcome | None]] = field(
        default_factory=list
    )

    async def list_due_to_close(self, now: datetime, limit: int) -> Sequence[UUID]:
        return list(self.cases)[:limit]

    async def lock_case(self, case_id: UUID):
        return self.cases.get(case_id)

    async def close(self, case_id, reason, retention_until, closed_at, appeal_outcome=None) -> None:  # type: ignore[no-untyped-def]
        self.closed.append((case_id, reason, closed_at, appeal_outcome))


class FakeRetainMedia:
    async def retain(self, session, media_ids, until, reason) -> None:  # type: ignore[no-untyped-def]
        return None
