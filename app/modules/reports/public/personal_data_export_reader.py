"""`PersonalDataExportProvider` of reports: the user's own report data for the export file
(reports.md §5.1; BRQ-02 S6.1, R8, AC10). The user's own data only: cases they filed, the
decisions and automated decisions addressed to them. Other people never appear, and a
reporter's identity never appears in what a reported user receives (BRQ-11 R4)."""

from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.domain.enums import ActionType
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    AutomatedDecisionModel,
    ModerationActionModel,
    ReportCaseModel,
)

_NOT_DECISIONS = (
    ActionType.APPROVE_EVENT.value,
    ActionType.RESTORE.value,
    ActionType.LIFT_AUTOMATED_DECISION.value,
)


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


class ReportsPersonalDataExportReader:
    module = "reports"

    def __init__(
        self, session_for: Callable[[], AbstractAsyncContextManager[AsyncSession]]
    ) -> None:
        self._session_for = session_for

    async def export_user_data(self, user_id: UUID) -> Mapping[str, object]:
        async with self._session_for() as session:
            return await self._export(session, user_id)

    async def _export(self, session: AsyncSession, user_id: UUID) -> Mapping[str, object]:
        cases = (
            (
                await session.execute(
                    select(ReportCaseModel)
                    .where(
                        ReportCaseModel.reporter_user_id == user_id,
                        ReportCaseModel.kind.in_(("report", "appeal", "guest_complaint")),
                    )
                    .order_by(ReportCaseModel.created_at)
                )
            )
            .scalars()
            .all()
        )
        actions = (
            (
                await session.execute(
                    select(ModerationActionModel)
                    .where(
                        ModerationActionModel.subject_user_id == user_id,
                        ModerationActionModel.action_type.not_in(_NOT_DECISIONS),
                        ModerationActionModel.rejected_at.is_(None),
                    )
                    .order_by(ModerationActionModel.created_at)
                )
            )
            .scalars()
            .all()
        )
        decisions = (
            (
                await session.execute(
                    select(AutomatedDecisionModel)
                    .where(AutomatedDecisionModel.user_id == user_id)
                    .order_by(AutomatedDecisionModel.applied_at)
                )
            )
            .scalars()
            .all()
        )
        return {
            "cases": [
                {
                    "case_number": case.case_number,
                    "kind": case.kind,
                    "target_type": case.target_type,
                    "category": case.category,
                    "description": case.description,
                    "status": case.status,
                    "created_at": _iso(case.created_at),
                    "due_at": _iso(case.due_at),
                    "outcome": case.outcome,
                    "appeal_outcome": case.appeal_outcome,
                    "reply": case.reply_text,
                    "replied_at": _iso(case.replied_at),
                }
                for case in cases
            ],
            "decisions": [
                {
                    "action_type": action.action_type,
                    "rule_code": action.rule_code,
                    "facts": action.reason,
                    "decided_at": _iso(action.created_at),
                    "starts_at": _iso(action.starts_at),
                    "ends_at": _iso(action.ends_at),
                }
                for action in actions
            ],
            "automated_decisions": [
                {
                    "decision_type": decision.decision_type,
                    "metric_name": decision.metric_name,
                    "metric_value": decision.metric_value,
                    "threshold": decision.threshold,
                    "status": decision.status,
                    "applied_at": _iso(decision.applied_at),
                    "lifted_at": _iso(decision.lifted_at),
                    "lift_reason": decision.lift_reason,
                }
                for decision in decisions
            ],
        }
