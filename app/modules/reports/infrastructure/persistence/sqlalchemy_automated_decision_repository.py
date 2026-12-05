from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.paging import sort_admin_query
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.reports.domain.entities import (
    AdminAutomatedDecisionFilter,
    AdminAutomatedDecisionRecord,
    AutomatedDecisionRecord,
    NewAutomatedDecision,
)
from app.modules.reports.domain.enums import (
    AppealOutcome,
    AutomatedDecisionStatus,
    AutomatedDecisionType,
    CaseKind,
    CaseStatus,
    LiftReason,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    AutomatedDecisionModel,
    ReportCaseModel,
    ReportTargetSnapshotModel,
)

D = AutomatedDecisionModel


class SqlAlchemyAutomatedDecisionRepository:
    """Automated decisions in the caller's transaction; it never commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_applied(
        self, user_id: UUID, decision_type: str, subject_id: UUID | None
    ) -> AutomatedDecisionRecord | None:
        statement = select(D).where(
            D.decision_type == decision_type, D.status == AutomatedDecisionStatus.APPLIED.value
        )
        if decision_type == AutomatedDecisionType.EVENT_AUTO_HIDE.value:
            statement = statement.where(D.subject_id == subject_id)
        else:
            statement = statement.where(D.user_id == user_id)
        model = (await self._session.execute(statement.limit(1))).scalar_one_or_none()
        return None if model is None else await self._record(model)

    async def add(self, decision: NewAutomatedDecision) -> bool:
        try:
            async with self._session.begin_nested():
                self._session.add(
                    D(
                        id=decision.id,
                        user_id=decision.user_id,
                        decision_type=decision.decision_type.value,
                        source_module=decision.source_module,
                        source_outbox_id=decision.source_outbox_id,
                        subject_type=decision.subject_type,
                        subject_id=decision.subject_id,
                        subject_snapshot_id=decision.subject_snapshot_id,
                        metric_name=decision.metric_name,
                        metric_value=decision.metric_value,
                        metric_numerator=decision.metric_numerator,
                        metric_denominator=decision.metric_denominator,
                        threshold=decision.threshold,
                        unit=decision.unit,
                        status=AutomatedDecisionStatus.APPLIED.value,
                        applied_at=decision.applied_at,
                        ends_at=decision.ends_at,
                        created_at=decision.created_at,
                    )
                )
                await self._session.flush()
        except IntegrityError:
            return False
        return True

    async def lock(self, decision_id: UUID) -> AutomatedDecisionRecord | None:
        model = (
            await self._session.execute(select(D).where(D.id == decision_id).with_for_update())
        ).scalar_one_or_none()
        return None if model is None else await self._record(model)

    async def lift(self, decision_id: UUID, reason: LiftReason, at: datetime) -> None:
        await self._session.execute(
            update(D)
            .where(D.id == decision_id)
            .values(
                status=AutomatedDecisionStatus.LIFTED.value, lifted_at=at, lift_reason=reason.value
            )
        )

    async def list_expired(self, now: datetime, limit: int) -> Sequence[UUID]:
        rows = await self._session.execute(
            select(D.id)
            .where(
                D.status == AutomatedDecisionStatus.APPLIED.value,
                D.ends_at.is_not(None),
                D.ends_at <= now,
            )
            .order_by(D.ends_at, D.id)
            .limit(limit)
        )
        return list(rows.scalars())

    async def get_for_user(
        self, user_id: UUID, decision_id: UUID
    ) -> AutomatedDecisionRecord | None:
        model = (
            await self._session.execute(select(D).where(D.id == decision_id, D.user_id == user_id))
        ).scalar_one_or_none()
        return None if model is None else await self._record(model)

    async def get_active(self, user_id: UUID, decision_type: str) -> AutomatedDecisionRecord | None:
        model = (
            await self._session.execute(
                select(D)
                .where(
                    D.user_id == user_id,
                    D.decision_type == decision_type,
                    D.status == AutomatedDecisionStatus.APPLIED.value,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        return None if model is None else await self._record(model)

    async def find_open_appeal(self, decision_id: UUID) -> UUID | None:
        return (
            await self._session.execute(
                select(ReportCaseModel.id).where(
                    ReportCaseModel.kind == CaseKind.APPEAL.value,
                    ReportCaseModel.appeal_of_automated_decision_id == decision_id,
                    ReportCaseModel.status != CaseStatus.CLOSED.value,
                )
            )
        ).scalar_one_or_none()

    async def list_decisions(
        self,
        filters: AdminAutomatedDecisionFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[AdminAutomatedDecisionRecord], int]:
        conditions = []
        if filters.user_id is not None:
            conditions.append(D.user_id == filters.user_id)
        if filters.status is not None:
            conditions.append(D.status == filters.status.value)
        base = select(D).where(*conditions)
        ordered = sort_admin_query(
            base,
            PaginationParams(
                page_number=offset // limit + 1,
                limit=limit,
                sorting_method=sorting_method,
                sort_key=sort_key,
            ),
            {"applied_at": D.applied_at},
            tie_breakers=(D.id,),
        )
        total = (
            await self._session.execute(select(func.count()).select_from(base.subquery()))
        ).scalar_one()
        rows = (await self._session.execute(ordered.offset(offset).limit(limit))).scalars()
        return [_admin_record(model) for model in rows], total

    async def _record(self, model: AutomatedDecisionModel) -> AutomatedDecisionRecord:
        appeal = (
            await self._session.execute(
                select(ReportCaseModel.id, ReportCaseModel.status, ReportCaseModel.appeal_outcome)
                .where(
                    ReportCaseModel.kind == CaseKind.APPEAL.value,
                    ReportCaseModel.appeal_of_automated_decision_id == model.id,
                )
                .limit(1)
            )
        ).first()
        title = None
        if model.subject_snapshot_id is not None:
            title = (
                await self._session.execute(
                    select(ReportTargetSnapshotModel.title).where(
                        ReportTargetSnapshotModel.id == model.subject_snapshot_id
                    )
                )
            ).scalar_one_or_none()
        return AutomatedDecisionRecord(
            id=model.id,
            user_id=model.user_id,
            decision_type=AutomatedDecisionType(model.decision_type),
            subject_type=model.subject_type,
            subject_id=model.subject_id,
            subject_title=title,
            metric_name=model.metric_name,
            metric_value=model.metric_value,
            threshold=model.threshold,
            unit=model.unit,
            status=AutomatedDecisionStatus(model.status),
            applied_at=model.applied_at,
            ends_at=model.ends_at,
            lifted_at=model.lifted_at,
            lift_reason=model.lift_reason,
            appeal_case_id=None if appeal is None else appeal.id,
            appeal_case_status=None if appeal is None else CaseStatus(appeal.status),
            appeal_outcome=(
                None
                if appeal is None or appeal.appeal_outcome is None
                else AppealOutcome(appeal.appeal_outcome)
            ),
        )


def _admin_record(model: AutomatedDecisionModel) -> AdminAutomatedDecisionRecord:
    return AdminAutomatedDecisionRecord(
        id=model.id,
        user_id=model.user_id,
        decision_type=AutomatedDecisionType(model.decision_type),
        subject_id=model.subject_id,
        metric_name=model.metric_name,
        metric_value=model.metric_value,
        threshold=model.threshold,
        unit=model.unit,
        status=AutomatedDecisionStatus(model.status),
        applied_at=model.applied_at,
        ends_at=model.ends_at,
        lifted_at=model.lifted_at,
        lift_reason=None if model.lift_reason is None else LiftReason(model.lift_reason),
    )
