from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.modules.reports.domain.entities import (
    AppealableAction,
    AppealableCase,
    AppealableDecision,
)
from app.modules.reports.domain.enums import (
    ActionType,
    AutomatedDecisionStatus,
    CaseKind,
    CaseOutcome,
    CaseStatus,
    Severity,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    AutomatedDecisionModel,
    ModerationActionModel,
    ReportCaseModel,
    ReportCaseStatusHistoryModel,
)

C = ReportCaseModel
M = ModerationActionModel
D = AutomatedDecisionModel
_NOT_DECISIONS = (
    ActionType.APPROVE_EVENT.value,
    ActionType.RESTORE.value,
    ActionType.LIFT_AUTOMATED_DECISION.value,
)


class SqlAlchemyAppealRepository:
    """What an appeal needs to read of its subject, in the caller's transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_own_case(self, user_id: UUID, case_id: UUID) -> AppealableCase | None:
        model = (
            await self._session.execute(
                select(C)
                .where(
                    C.id == case_id,
                    C.reporter_user_id == user_id,
                    C.kind.in_((CaseKind.REPORT.value, CaseKind.APPEAL.value)),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if model is None:
            return None
        appeal = aliased(C)
        has_appeal = (
            await self._session.execute(
                select(
                    exists().where(
                        appeal.kind == CaseKind.APPEAL.value, appeal.appeal_of_case_id == model.id
                    )
                )
            )
        ).scalar_one()
        return AppealableCase(
            id=model.id,
            case_number=model.case_number,
            kind=CaseKind(model.kind),
            status=CaseStatus(model.status),
            outcome=None if model.outcome is None else CaseOutcome(model.outcome),
            appeal_until=model.appeal_until,
            reporter_user_id=model.reporter_user_id,
            reporter_email=model.reporter_email,
            severity=None if model.severity is None else Severity(model.severity),
            has_appeal=bool(has_appeal),
        )

    async def get_own_action(self, user_id: UUID, action_id: UUID) -> AppealableAction | None:
        model = (
            await self._session.execute(
                select(M).where(
                    M.id == action_id,
                    M.subject_user_id == user_id,
                    M.action_type.not_in(_NOT_DECISIONS),
                    M.rejected_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if model is None:
            return None
        restore = aliased(M)
        appeal = aliased(C)
        reverted = (
            await self._session.execute(
                select(
                    exists().where(
                        restore.action_type == ActionType.RESTORE.value,
                        restore.reverts_action_id == model.id,
                    )
                )
            )
        ).scalar_one()
        has_appeal = (
            await self._session.execute(
                select(
                    exists().where(
                        appeal.kind == CaseKind.APPEAL.value, appeal.appeal_of_action_id == model.id
                    )
                )
            )
        ).scalar_one()
        return AppealableAction(
            id=model.id,
            appeal_until=model.appeal_until,
            is_reverted=bool(reverted),
            has_appeal=bool(has_appeal),
        )

    async def get_own_decision(self, user_id: UUID, decision_id: UUID) -> AppealableDecision | None:
        model = (
            await self._session.execute(
                select(D).where(D.id == decision_id, D.user_id == user_id).with_for_update()
            )
        ).scalar_one_or_none()
        if model is None:
            return None
        appeal = aliased(C)
        has_appeal = (
            await self._session.execute(
                select(
                    exists().where(
                        appeal.kind == CaseKind.APPEAL.value,
                        appeal.appeal_of_automated_decision_id == model.id,
                    )
                )
            )
        ).scalar_one()
        return AppealableDecision(
            id=model.id,
            status=AutomatedDecisionStatus(model.status),
            has_appeal=bool(has_appeal),
        )

    async def mark_appealed(self, case_id: UUID, at: datetime) -> None:
        await self._session.execute(
            update(C).where(C.id == case_id).values(status=CaseStatus.APPEALED.value, updated_at=at)
        )
        self._session.add(
            ReportCaseStatusHistoryModel(
                id=uuid4(), case_id=case_id, status=CaseStatus.APPEALED.value, occurred_at=at
            )
        )
        await self._session.flush()
