from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.domain.entities import AppealSubjectRecord, CaseViewRecord, HistoryEntry
from app.modules.reports.domain.enums import (
    AppealOutcome,
    AppealSubjectType,
    CaseKind,
    CaseOutcome,
    CaseStatus,
    Category,
    TargetType,
)
from app.modules.reports.domain.rules.reporter_view import REPORTER_VISIBLE_KINDS
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    AutomatedDecisionModel,
    ModerationActionModel,
    ReportCaseEvidenceModel,
    ReportCaseModel,
    ReportCaseStatusHistoryModel,
    ReportTargetSnapshotModel,
)

_VISIBLE_KINDS = tuple(kind.value for kind in REPORTER_VISIBLE_KINDS)


class SqlAlchemyCaseViewRepository:
    """Read side of `reports_get_case`: the caller's own cases only."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_own_case(self, user_id: UUID, case_id: UUID) -> CaseViewRecord | None:
        model = (
            await self._session.execute(
                select(ReportCaseModel).where(
                    ReportCaseModel.id == case_id,
                    ReportCaseModel.reporter_user_id == user_id,
                    ReportCaseModel.kind.in_(_VISIBLE_KINDS),
                )
            )
        ).scalar_one_or_none()
        if model is None:
            return None
        return CaseViewRecord(
            id=model.id,
            case_number=model.case_number,
            kind=CaseKind(model.kind),
            target_type=TargetType(model.target_type),
            target_id=model.target_id,
            target_owner_user_id=model.target_owner_user_id,
            target_title=await self._snapshot_title(model.snapshot_id),
            # A reporter's own case is never an event review, so it has a category.
            category=Category(cast(str, model.category)),
            description=model.description,
            evidence_media_ids=await self._evidence(model.id),
            happened_offline=model.happened_offline,
            offline_date=model.offline_date,
            contact_allowed=model.contact_allowed,
            status=CaseStatus(model.status),
            created_at=model.created_at,
            due_at=model.due_at,
            review_due_at=model.review_due_at,
            history=await self._history(model.id),
            reply_text=model.reply_text,
            replied_at=model.replied_at,
            outcome=None if model.outcome is None else CaseOutcome(model.outcome),
            appeal_outcome=(
                None if model.appeal_outcome is None else AppealOutcome(model.appeal_outcome)
            ),
            appeal_until=model.appeal_until,
            appeal_case_id=await self._appeal_case(model),
            appeal_of=await self._appeal_of(model),
        )

    async def _snapshot_title(self, snapshot_id: UUID | None) -> str | None:
        if snapshot_id is None:
            return None
        return (
            await self._session.execute(
                select(ReportTargetSnapshotModel.title).where(
                    ReportTargetSnapshotModel.id == snapshot_id
                )
            )
        ).scalar_one_or_none()

    async def _evidence(self, case_id: UUID) -> tuple[UUID, ...]:
        rows = await self._session.execute(
            select(ReportCaseEvidenceModel.media_id)
            .where(ReportCaseEvidenceModel.case_id == case_id)
            .order_by(ReportCaseEvidenceModel.position)
        )
        return tuple(rows.scalars())

    async def _history(self, case_id: UUID) -> tuple[HistoryEntry, ...]:
        rows = await self._session.execute(
            select(ReportCaseStatusHistoryModel)
            .where(ReportCaseStatusHistoryModel.case_id == case_id)
            .order_by(ReportCaseStatusHistoryModel.occurred_at, ReportCaseStatusHistoryModel.id)
        )
        return tuple(
            HistoryEntry(CaseStatus(row.status), row.occurred_at) for row in rows.scalars()
        )

    async def _appeal_case(self, model: ReportCaseModel) -> UUID | None:
        if model.kind == CaseKind.APPEAL.value:
            return None
        return (
            await self._session.execute(
                select(ReportCaseModel.id).where(
                    ReportCaseModel.kind == CaseKind.APPEAL.value,
                    ReportCaseModel.appeal_of_case_id == model.id,
                )
            )
        ).scalar_one_or_none()

    async def _appeal_of(self, model: ReportCaseModel) -> AppealSubjectRecord | None:
        if model.kind != CaseKind.APPEAL.value or model.appeal_subject_type is None:
            return None
        subject_type = AppealSubjectType(model.appeal_subject_type)
        if subject_type is AppealSubjectType.CASE_REPLY and model.appeal_of_case_id is not None:
            number = (
                await self._session.execute(
                    select(ReportCaseModel.case_number).where(
                        ReportCaseModel.id == model.appeal_of_case_id
                    )
                )
            ).scalar_one_or_none()
            return AppealSubjectRecord(subject_type, model.appeal_of_case_id, number, None)
        if (
            subject_type is AppealSubjectType.MODERATION_DECISION
            and model.appeal_of_action_id is not None
        ):
            action_type = (
                await self._session.execute(
                    select(ModerationActionModel.action_type).where(
                        ModerationActionModel.id == model.appeal_of_action_id
                    )
                )
            ).scalar_one_or_none()
            return AppealSubjectRecord(subject_type, model.appeal_of_action_id, None, action_type)
        if (
            subject_type is AppealSubjectType.AUTOMATED_DECISION
            and model.appeal_of_automated_decision_id is not None
        ):
            decision_type = (
                await self._session.execute(
                    select(AutomatedDecisionModel.decision_type).where(
                        AutomatedDecisionModel.id == model.appeal_of_automated_decision_id
                    )
                )
            ).scalar_one_or_none()
            return AppealSubjectRecord(
                subject_type, model.appeal_of_automated_decision_id, None, decision_type
            )
        return None
