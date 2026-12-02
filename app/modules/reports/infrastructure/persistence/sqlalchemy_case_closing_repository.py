from collections.abc import Sequence
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.domain.entities import CaseToClose
from app.modules.reports.domain.enums import (
    ActionType,
    AppealOutcome,
    CaseKind,
    CaseOutcome,
    CaseStatus,
    CloseReason,
    GroupStatus,
    Severity,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ModerationActionModel,
    ReportCaseEvidenceModel,
    ReportCaseGroupModel,
    ReportCaseModel,
    ReportCaseStatusHistoryModel,
    ReportTargetSnapshotModel,
)


class SqlAlchemyCaseClosingRepository:
    """Closing of cases in the caller's transaction; it never commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_answered_due(self, now: datetime, limit: int) -> Sequence[UUID]:
        rows = await self._session.execute(
            select(ReportCaseModel.id)
            .where(
                ReportCaseModel.status == CaseStatus.ANSWERED.value,
                ReportCaseModel.appeal_until.is_not(None),
                ReportCaseModel.appeal_until <= now,
            )
            .order_by(ReportCaseModel.appeal_until, ReportCaseModel.id)
            .limit(limit)
        )
        return list(rows.scalars())

    async def lock_case(self, case_id: UUID) -> CaseToClose | None:
        model = (
            await self._session.execute(
                select(ReportCaseModel).where(ReportCaseModel.id == case_id).with_for_update()
            )
        ).scalar_one_or_none()
        if model is None:
            return None
        return CaseToClose(
            id=model.id,
            case_number=model.case_number,
            kind=CaseKind(model.kind),
            status=CaseStatus(model.status),
            severity=None if model.severity is None else Severity(model.severity),
            reporter_user_id=model.reporter_user_id,
            reporter_email=model.reporter_email,
            outcome=None if model.outcome is None else CaseOutcome(model.outcome),
            appeal_outcome=(
                None if model.appeal_outcome is None else AppealOutcome(model.appeal_outcome)
            ),
            appeal_until=model.appeal_until,
            has_permanent_ban=await self._has_permanent_ban(case_id),
            retained_media_ids=await self._retained_media(model),
        )

    async def close(
        self,
        case_id: UUID,
        reason: CloseReason,
        retention_until: datetime,
        closed_at: datetime,
        appeal_outcome: AppealOutcome | None = None,
    ) -> None:
        values: dict[str, object] = {
            "status": CaseStatus.CLOSED.value,
            "closed_at": closed_at,
            "close_reason": reason.value,
            "retention_until": retention_until,
            "updated_at": closed_at,
        }
        if appeal_outcome is not None:
            values["appeal_outcome"] = appeal_outcome.value
        await self._session.execute(
            update(ReportCaseModel).where(ReportCaseModel.id == case_id).values(**values)
        )
        self._session.add(
            ReportCaseStatusHistoryModel(
                id=uuid4(),
                case_id=case_id,
                status=CaseStatus.CLOSED.value,
                occurred_at=closed_at,
            )
        )
        await self._session.flush()
        await self._close_group(case_id, closed_at)

    async def _has_permanent_ban(self, case_id: UUID) -> bool:
        """A `ban` without end that no `restore` reverted (BRQ-11 R9)."""
        ban = ModerationActionModel
        restore = ModerationActionModel.__table__.alias("restore")
        stmt = select(
            exists().where(
                ban.case_id == case_id,
                ban.action_type == ActionType.BAN.value,
                ban.ends_at.is_(None),
                ~exists().where(
                    restore.c.action_type == ActionType.RESTORE.value,
                    restore.c.reverts_action_id == ban.id,
                ),
            )
        )
        return bool((await self._session.execute(stmt)).scalar_one())

    async def _retained_media(self, case: ReportCaseModel) -> tuple[UUID, ...]:
        media_ids: list[UUID] = []
        if case.snapshot_id is not None:
            snapshot_media = (
                await self._session.execute(
                    select(ReportTargetSnapshotModel.media_ids).where(
                        ReportTargetSnapshotModel.id == case.snapshot_id
                    )
                )
            ).scalar_one_or_none()
            media_ids.extend(snapshot_media or [])
        evidence = await self._session.execute(
            select(ReportCaseEvidenceModel.media_id)
            .where(ReportCaseEvidenceModel.case_id == case.id)
            .order_by(ReportCaseEvidenceModel.position)
        )
        media_ids.extend(evidence.scalars())
        return tuple(dict.fromkeys(media_ids))

    async def _close_group(self, case_id: UUID, closed_at: datetime) -> None:
        group_id = (
            await self._session.execute(
                select(ReportCaseModel.group_id).where(ReportCaseModel.id == case_id)
            )
        ).scalar_one_or_none()
        if group_id is None:
            return
        open_members = (
            await self._session.execute(
                select(func.count())
                .select_from(ReportCaseModel)
                .where(
                    ReportCaseModel.group_id == group_id,
                    ReportCaseModel.status != CaseStatus.CLOSED.value,
                )
            )
        ).scalar_one()
        if open_members:
            return
        await self._session.execute(
            update(ReportCaseGroupModel)
            .where(
                ReportCaseGroupModel.id == group_id,
                ReportCaseGroupModel.status != GroupStatus.CLOSED.value,
            )
            .values(status=GroupStatus.CLOSED.value, closed_at=closed_at)
        )
