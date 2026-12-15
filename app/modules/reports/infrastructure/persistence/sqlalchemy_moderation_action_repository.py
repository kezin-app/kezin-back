from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, exists, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.modules.reports.domain.entities import (
    FinalizationState,
    ModerationActionRecord,
    NewModerationAction,
    TargetHide,
)
from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
    AgeCheckOutcome,
    AppealOutcome,
    CaseKind,
    CaseOutcome,
    CaseStatus,
    RestrictionKind,
    Severity,
    TargetType,
)
from app.modules.reports.domain.rules.photo_finalization import (
    IMAGE_HIDE_ACTIONS,
    claim_unfounded,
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


def _outcome(value: str | None) -> CaseOutcome | None:
    return None if value is None else CaseOutcome(value)


def _appeal_outcome(value: str | None) -> AppealOutcome | None:
    return None if value is None else AppealOutcome(value)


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

    async def decide_age_check(
        self, action_id: UUID, outcome: AgeCheckOutcome, staff_id: UUID, at: datetime
    ) -> None:
        await self._session.execute(
            update(M)
            .where(M.id == action_id)
            .values(
                age_check_outcome=outcome.value,
                age_check_decided_at=at,
                age_check_decided_by=staff_id,
            )
        )

    async def lock_image(self, target_type: TargetType, target_id: UUID) -> None:
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"reports.image:{target_type.value}:{target_id}"},
        )

    async def list_image_hides(
        self, target_type: TargetType, target_id: UUID
    ) -> Sequence[TargetHide]:
        rows = (
            await self._session.execute(
                select(M, _reverted(M.id))
                .where(
                    M.target_type == target_type.value,
                    M.target_id == target_id,
                    M.action_type.in_(sorted(item.value for item in IMAGE_HIDE_ACTIONS)),
                    M.rejected_at.is_(None),
                )
                .order_by(M.appeal_until, M.id)
                .with_for_update(of=M)
                .execution_options(populate_existing=True)
            )
        ).all()
        # A second statement, so the cases are read as committed once the hides are locked.
        case_ids = {model.case_id for model, _ in rows if model.case_id is not None}
        cases = {
            case.id: case
            for case in await self._session.execute(
                select(
                    ReportCaseModel.id,
                    ReportCaseModel.kind,
                    ReportCaseModel.status,
                    ReportCaseModel.outcome,
                    ReportCaseModel.appeal_outcome,
                ).where(ReportCaseModel.id.in_(case_ids))
            )
        }
        hides = []
        for model, is_reverted in rows:
            case = cases.get(model.case_id)
            hides.append(
                TargetHide(
                    action=_record(model, is_reverted),
                    finalized=model.finalized_emitted_at is not None,
                    case_kind=None if case is None else CaseKind(case.kind),
                    case_status=None if case is None else CaseStatus(case.status),
                    case_outcome=_outcome(None if case is None else case.outcome),
                    case_appeal_outcome=_appeal_outcome(
                        None if case is None else case.appeal_outcome
                    ),
                )
            )
        return hides

    async def list_finalization_candidates(self, now: datetime, limit: int) -> Sequence[UUID]:
        rows = await self._session.execute(
            select(M.id)
            .where(
                M.finalized_emitted_at.is_(None),
                M.action_type.in_(
                    (ActionType.HIDE_PROFILE_PHOTO.value, ActionType.HIDE_CONTENT.value)
                ),
                M.target_type.in_(
                    (
                        TargetType.AVATAR.value,
                        TargetType.COVER_PHOTO.value,
                        TargetType.PHOTO.value,
                    )
                ),
                M.rejected_at.is_(None),
                M.appeal_until.is_not(None),
                M.appeal_until <= now,
                ~_reverted(M.id),
            )
            .order_by(M.appeal_until, M.id)
            .limit(limit)
        )
        return list(rows.scalars())

    async def finalization_state(self, action_id: UUID) -> FinalizationState | None:
        action = await self.lock_action(action_id)
        if action is None:
            return None
        model = (
            await self._session.execute(select(M.finalized_emitted_at).where(M.id == action_id))
        ).scalar_one()
        case = None
        pending = False
        if action.case_id is not None:
            case = (
                await self._session.execute(
                    select(
                        ReportCaseModel.status,
                        ReportCaseModel.due_at,
                        ReportCaseModel.outcome,
                        ReportCaseModel.appeal_outcome,
                    ).where(ReportCaseModel.id == action.case_id)
                )
            ).first()
            pending = bool(
                (
                    await self._session.execute(
                        select(
                            exists().where(
                                ReportCaseModel.kind == "appeal",
                                ReportCaseModel.appeal_of_action_id == action_id,
                                ReportCaseModel.status != "closed",
                            )
                        )
                    )
                ).scalar_one()
            )
        other = aliased(ModerationActionModel)
        target_hide_finalized = (
            await self._session.execute(
                select(
                    exists().where(
                        other.target_type == action.target_type.value,
                        other.target_id == action.target_id,
                        other.id != action_id,
                        other.finalized_emitted_at.is_not(None),
                        ~_reverted(other.id),
                    )
                )
            )
        ).scalar_one()
        return FinalizationState(
            action=action,
            finalized=model is not None,
            is_system_hide=action.actor_kind is ActorKind.SYSTEM,
            has_pending_appeal=pending,
            case_decided=case is not None
            and case.status in ("decided", "answered", "appealed", "closed"),
            case_due_at=None if case is None else case.due_at,
            claim_unfounded=case is not None
            and claim_unfounded(_outcome(case.outcome), _appeal_outcome(case.appeal_outcome)),
            target_hide_finalized=bool(target_hide_finalized),
        )

    async def mark_finalized_emitted(self, action_id: UUID, at: datetime) -> None:
        await self._session.execute(
            update(M).where(M.id == action_id).values(finalized_emitted_at=at)
        )
