from collections.abc import Sequence
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.domain.entities import NewCaseSnapshot, RejectedActionRef, ReviewCaseRef
from app.modules.reports.domain.enums import ActionType, CaseKind, CaseStatus
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ModerationActionModel,
    ReportCaseModel,
    ReportCaseStatusHistoryModel,
    ReportTargetSnapshotModel,
)

C = ReportCaseModel
_REVIEW = CaseKind.EVENT_REVIEW.value
_REOPENABLE = (
    CaseStatus.DECIDED.value,
    CaseStatus.ANSWERED.value,
    CaseStatus.APPEALED.value,
    CaseStatus.CLOSED.value,
)


class SqlAlchemyEventReviewRepository:
    """Event review cases and the rejections of event actions, in the caller's transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_review_case(self, event_id: UUID, review_round: int) -> ReviewCaseRef | None:
        row = (
            await self._session.execute(
                select(C.id, C.review_round, C.status).where(
                    C.kind == _REVIEW, C.target_id == event_id, C.review_round == review_round
                )
            )
        ).first()
        return (
            None if row is None else ReviewCaseRef(row.id, row.review_round, CaseStatus(row.status))
        )

    async def list_open_review_cases(self, event_id: UUID) -> Sequence[UUID]:
        rows = await self._session.execute(
            select(C.id).where(
                C.kind == _REVIEW, C.target_id == event_id, C.status != CaseStatus.CLOSED.value
            )
        )
        return list(rows.scalars())

    async def next_review_round(self, event_id: UUID) -> int:
        highest = (
            await self._session.execute(
                select(func.max(C.review_round)).where(C.kind == _REVIEW, C.target_id == event_id)
            )
        ).scalar_one()
        return 1 if highest is None else int(highest) + 1

    async def add_snapshot(self, snapshot: NewCaseSnapshot) -> None:
        self._session.add(
            ReportTargetSnapshotModel(
                id=snapshot.id,
                target_type=snapshot.target_type.value,
                target_id=snapshot.target_id,
                owner_user_id=snapshot.owner_user_id,
                title=snapshot.title[:200],
                payload=snapshot.payload,
                media_ids=list(snapshot.media_ids),
                captured_at=snapshot.captured_at,
            )
        )
        await self._session.flush()

    async def get_rejected_action(self, action_id: UUID) -> RejectedActionRef | None:
        row = (
            await self._session.execute(
                select(
                    ModerationActionModel.id,
                    ModerationActionModel.case_id,
                    ModerationActionModel.action_type,
                    ModerationActionModel.expected_target_state,
                )
                .where(ModerationActionModel.id == action_id)
                .with_for_update()
            )
        ).first()
        return (
            None
            if row is None
            else RejectedActionRef(
                row.id, row.case_id, ActionType(row.action_type), row.expected_target_state
            )
        )

    async def mark_rejected(self, action_id: UUID, reason: str, at: datetime) -> None:
        await self._session.execute(
            update(ModerationActionModel)
            .where(
                ModerationActionModel.id == action_id, ModerationActionModel.rejected_at.is_(None)
            )
            .values(rejected_at=at, rejection_reason=reason)
        )

    async def reopen_case(self, case_id: UUID, at: datetime) -> bool:
        reopened = await self._session.execute(
            update(C)
            .where(C.id == case_id, C.status.in_(_REOPENABLE))
            .values(
                status=CaseStatus.RECEIVED.value,
                decided_at=None,
                closed_at=None,
                close_reason=None,
                retention_until=None,
                updated_at=at,
            )
            .returning(C.id)
        )
        if reopened.scalar_one_or_none() is None:
            return False
        self._session.add(
            ReportCaseStatusHistoryModel(
                id=uuid4(), case_id=case_id, status=CaseStatus.RECEIVED.value, occurred_at=at
            )
        )
        await self._session.flush()
        return True
