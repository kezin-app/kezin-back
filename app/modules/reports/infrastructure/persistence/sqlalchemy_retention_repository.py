from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.domain.entities import PurgedCases
from app.modules.reports.domain.enums import CaseStatus
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    AutomatedDecisionModel,
    ModerationActionModel,
    ReportCaseEvidenceModel,
    ReportCaseGroupModel,
    ReportCaseModel,
    ReportCasePoliceReportModel,
    ReportCaseStatusHistoryModel,
    ReportTargetSnapshotModel,
)

C = ReportCaseModel


class SqlAlchemyRetentionRepository:
    """Retention purge of closed cases, in the caller's transaction; it never commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_purgeable(self, now: datetime, limit: int) -> Sequence[UUID]:
        rows = await self._session.execute(
            select(C.id)
            .where(
                C.status == CaseStatus.CLOSED.value,
                C.retention_until.is_not(None),
                C.retention_until <= now,
                ~exists().where(ReportCasePoliceReportModel.case_id == C.id),
            )
            .order_by(C.retention_until, C.id)
            .limit(limit)
        )
        return list(rows.scalars())

    async def purge(self, case_ids: Sequence[UUID]) -> PurgedCases:
        ids = list(case_ids)
        if not ids:
            return PurgedCases((), ())
        locked = list(
            (
                await self._session.execute(
                    select(C.id, C.snapshot_id, C.group_id)
                    .where(
                        C.id.in_(ids),
                        C.status == CaseStatus.CLOSED.value,
                        ~exists().where(ReportCasePoliceReportModel.case_id == C.id),
                    )
                    .with_for_update()
                )
            ).all()
        )
        purge_ids = [row.id for row in locked]
        if not purge_ids:
            return PurgedCases((), ())
        snapshot_ids = {row.snapshot_id for row in locked if row.snapshot_id is not None}
        group_ids = {row.group_id for row in locked if row.group_id is not None}
        media_ids: list[UUID] = []
        evidence = await self._session.execute(
            select(ReportCaseEvidenceModel.media_id).where(
                ReportCaseEvidenceModel.case_id.in_(purge_ids)
            )
        )
        media_ids.extend(evidence.scalars())
        # Detach what other rows keep: the action log keeps its rows without the case, an appeal
        # keeps its own retention without the case it appealed.
        await self._session.execute(
            update(ModerationActionModel)
            .where(ModerationActionModel.case_id.in_(purge_ids))
            .values(case_id=None)
        )
        await self._session.execute(
            update(C).where(C.appeal_of_case_id.in_(purge_ids)).values(appeal_of_case_id=None)
        )
        await self._session.execute(
            delete(ReportCaseEvidenceModel).where(ReportCaseEvidenceModel.case_id.in_(purge_ids))
        )
        await self._session.execute(
            delete(ReportCaseStatusHistoryModel).where(
                ReportCaseStatusHistoryModel.case_id.in_(purge_ids)
            )
        )
        await self._session.execute(delete(C).where(C.id.in_(purge_ids)))
        media_ids.extend(await self._delete_snapshots(snapshot_ids))
        await self._delete_empty_groups(group_ids)
        return PurgedCases(tuple(purge_ids), tuple(dict.fromkeys(media_ids)))

    async def _delete_snapshots(self, snapshot_ids: set[UUID]) -> list[UUID]:
        """Snapshots no case or automated decision uses any more go with their images."""
        if not snapshot_ids:
            return []
        unused = list(
            (
                await self._session.execute(
                    select(ReportTargetSnapshotModel.id, ReportTargetSnapshotModel.media_ids).where(
                        ReportTargetSnapshotModel.id.in_(snapshot_ids),
                        ~exists().where(C.snapshot_id == ReportTargetSnapshotModel.id),
                        ~exists().where(
                            AutomatedDecisionModel.subject_snapshot_id
                            == ReportTargetSnapshotModel.id
                        ),
                    )
                )
            ).all()
        )
        if not unused:
            return []
        await self._session.execute(
            delete(ReportTargetSnapshotModel).where(
                ReportTargetSnapshotModel.id.in_([row.id for row in unused])
            )
        )
        return [media_id for row in unused for media_id in (row.media_ids or [])]

    async def _delete_empty_groups(self, group_ids: set[UUID]) -> None:
        if not group_ids:
            return
        await self._session.execute(
            update(ModerationActionModel)
            .where(
                ModerationActionModel.group_id.in_(group_ids),
                ~exists().where(C.group_id == ModerationActionModel.group_id),
            )
            .values(group_id=None)
        )
        await self._session.execute(
            delete(ReportCaseGroupModel).where(
                ReportCaseGroupModel.id.in_(group_ids),
                ~exists().where(C.group_id == ReportCaseGroupModel.id),
            )
        )
