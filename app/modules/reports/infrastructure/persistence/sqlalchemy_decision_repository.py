from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.modules.reports.domain.entities import DecisionRecord
from app.modules.reports.domain.enums import (
    ActionType,
    CaseKind,
    RestrictionKind,
    TargetType,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ModerationActionModel,
    ReportCaseModel,
    ReportTargetSnapshotModel,
)

M = ModerationActionModel
# Actions that restrict or inform nobody are not decisions (reports.yaml `ReportDecisionType`).
_NOT_DECISIONS = (
    ActionType.APPROVE_EVENT.value,
    ActionType.RESTORE.value,
    ActionType.LIFT_AUTOMATED_DECISION.value,
)


class SqlAlchemyDecisionRepository:
    """Read side of `reports_get_decision`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_decision(self, subject_user_id: UUID, action_id: UUID) -> DecisionRecord | None:
        model = (
            await self._session.execute(
                select(M).where(
                    M.id == action_id,
                    M.subject_user_id == subject_user_id,
                    M.action_type.not_in(_NOT_DECISIONS),
                    M.rejected_at.is_(None),
                    M.rule_code.is_not(None),
                    M.reason.is_not(None),
                )
            )
        ).scalar_one_or_none()
        if model is None or model.rule_code is None or model.reason is None:
            return None
        restore = aliased(M)
        is_reverted = (
            await self._session.execute(
                select(
                    exists().where(
                        restore.action_type == ActionType.RESTORE.value,
                        restore.reverts_action_id == model.id,
                    )
                )
            )
        ).scalar_one()
        return DecisionRecord(
            id=model.id,
            action_type=ActionType(model.action_type),
            restriction_kind=(
                None if model.restriction_kind is None else RestrictionKind(model.restriction_kind)
            ),
            target_type=TargetType(model.target_type),
            target_id=model.target_id,
            subject_user_id=subject_user_id,
            target_title=await self._target_title(model.case_id),
            rule_code=model.rule_code,
            reason=model.reason,
            created_at=model.created_at,
            starts_at=model.starts_at,
            ends_at=model.ends_at,
            appeal_until=model.appeal_until,
            finalized=model.finalized_emitted_at is not None,
            ended=model.ended_emitted_at is not None,
            is_reverted=bool(is_reverted),
            appeal_case_id=await self._appeal_case(model.id),
        )

    async def _target_title(self, case_id: UUID | None) -> str | None:
        if case_id is None:
            return None
        return (
            await self._session.execute(
                select(ReportTargetSnapshotModel.title)
                .join(ReportCaseModel, ReportCaseModel.snapshot_id == ReportTargetSnapshotModel.id)
                .where(ReportCaseModel.id == case_id)
            )
        ).scalar_one_or_none()

    async def _appeal_case(self, action_id: UUID) -> UUID | None:
        return (
            await self._session.execute(
                select(ReportCaseModel.id).where(
                    ReportCaseModel.kind == CaseKind.APPEAL.value,
                    ReportCaseModel.appeal_of_action_id == action_id,
                )
            )
        ).scalar_one_or_none()
