from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.modules.reports.domain.entities import ModerationActionRecord, NewModerationAction
from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
    RestrictionKind,
    Severity,
    TargetType,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ModerationActionModel,
    ReportCaseModel,
)

M = ModerationActionModel


def _reverted(action_id: Any) -> ColumnElement[bool]:
    """SQL: a `restore` row references the action."""
    restore = aliased(ModerationActionModel)
    return exists().where(
        restore.action_type == ActionType.RESTORE.value, restore.reverts_action_id == action_id
    )


def _record(model: ModerationActionModel, is_reverted: bool) -> ModerationActionRecord:
    return ModerationActionRecord(
        id=model.id,
        case_id=model.case_id,
        group_id=model.group_id,
        actor_kind=ActorKind(model.actor_kind),
        action_type=ActionType(model.action_type),
        restriction_kind=(
            None if model.restriction_kind is None else RestrictionKind(model.restriction_kind)
        ),
        target_type=TargetType(model.target_type),
        target_id=model.target_id,
        subject_user_id=model.subject_user_id,
        rule_code=model.rule_code,
        severity=None if model.severity is None else Severity(model.severity),
        is_interim=model.is_interim,
        is_suspected_minor=model.is_suspected_minor,
        expected_target_state=model.expected_target_state,
        review_round=model.review_round,
        starts_at=model.starts_at,
        ends_at=model.ends_at,
        appeal_until=model.appeal_until,
        age_check_due_at=model.age_check_due_at,
        age_check_outcome=model.age_check_outcome,
        applied_emitted_at=model.applied_emitted_at,
        ended_emitted_at=model.ended_emitted_at,
        is_reverted=is_reverted,
        created_at=model.created_at,
    )


class SqlAlchemyModerationActionRepository:
    """Moderation actions in the caller's transaction; it never commits. Only the dispatch
    bookkeeping columns are ever updated (reports.md §2.7, BRQ-13 R6)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def case_exists(self, case_id: UUID) -> bool:
        found = await self._session.execute(
            select(ReportCaseModel.id).where(ReportCaseModel.id == case_id).with_for_update()
        )
        return found.scalar_one_or_none() is not None

    async def lock_action(self, action_id: UUID) -> ModerationActionRecord | None:
        model = (
            await self._session.execute(select(M).where(M.id == action_id).with_for_update())
        ).scalar_one_or_none()
        if model is None:
            return None
        reverted = (await self._session.execute(select(_reverted(model.id)))).scalar_one()
        return _record(model, bool(reverted))

    async def add(self, action: NewModerationAction) -> None:
        self._session.add(
            M(
                id=action.id,
                case_id=action.case_id,
                group_id=action.group_id,
                actor_kind=action.actor_kind.value,
                actor_staff_id=action.actor_staff_id,
                action_type=action.action_type.value,
                restriction_kind=(
                    None if action.restriction_kind is None else action.restriction_kind.value
                ),
                target_type=action.target_type.value,
                target_id=action.target_id,
                subject_user_id=action.subject_user_id,
                rule_code=action.rule_code,
                reason=action.reason,
                severity=None if action.severity is None else action.severity.value,
                is_interim=action.is_interim,
                is_suspected_minor=action.is_suspected_minor,
                expected_target_state=action.expected_target_state,
                review_round=action.review_round,
                restore_reason=None
                if action.restore_reason is None
                else action.restore_reason.value,
                age_check_due_at=action.age_check_due_at,
                starts_at=action.starts_at,
                ends_at=action.ends_at,
                appeal_until=action.appeal_until,
                reverts_action_id=action.reverts_action_id,
                automated_decision_id=action.automated_decision_id,
                evidence_ref=action.evidence_ref,
                authority_order_ref=action.authority_order_ref,
                police_report_ref=action.police_report_ref,
                created_at=action.created_at,
                applied_emitted_at=action.applied_emitted_at,
            )
        )
        await self._session.flush()

    async def list_due_starts(self, now: datetime, limit: int) -> Sequence[UUID]:
        rows = await self._session.execute(
            select(M.id)
            .where(
                M.applied_emitted_at.is_(None),
                M.starts_at <= now,
                M.action_type.not_in(
                    (ActionType.RESTORE.value, ActionType.LIFT_AUTOMATED_DECISION.value)
                ),
                ~_reverted(M.id),
            )
            .order_by(M.starts_at, M.id)
            .limit(limit)
        )
        return list(rows.scalars())

    async def list_due_ends(self, now: datetime, limit: int) -> Sequence[UUID]:
        rows = await self._session.execute(
            select(M.id)
            .where(
                M.ended_emitted_at.is_(None),
                M.ends_at.is_not(None),
                M.ends_at <= now,
                M.applied_emitted_at.is_not(None),
                ~_reverted(M.id),
            )
            .order_by(M.ends_at, M.id)
            .limit(limit)
        )
        return list(rows.scalars())

    async def list_due_age_checks(self, now: datetime, limit: int) -> Sequence[UUID]:
        rows = await self._session.execute(
            select(M.id)
            .where(
                M.is_suspected_minor.is_(True),
                M.age_check_outcome.is_(None),
                M.age_check_due_at.is_not(None),
                M.age_check_due_at <= now,
                ~_reverted(M.id),
            )
            .order_by(M.age_check_due_at, M.id)
            .limit(limit)
        )
        return list(rows.scalars())

    async def mark_applied_emitted(self, action_id: UUID, at: datetime) -> None:
        await self._session.execute(
            update(M).where(M.id == action_id).values(applied_emitted_at=at)
        )

    async def mark_ended_emitted(self, action_id: UUID, at: datetime) -> None:
        await self._session.execute(update(M).where(M.id == action_id).values(ended_emitted_at=at))

    async def expire_age_check(self, action_id: UUID, at: datetime) -> None:
        await self._session.execute(
            update(M)
            .where(M.id == action_id)
            .values(age_check_outcome="expired", age_check_decided_at=at)
        )
