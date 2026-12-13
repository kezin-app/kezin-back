from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.domain.entities import DeadlineCase
from app.modules.reports.domain.enums import CaseKind, CaseStatus
from app.modules.reports.domain.rules.case_reply import NO_REPLY_KINDS
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import ReportCaseModel

C = ReportCaseModel
_UNANSWERED = (
    CaseStatus.RECEIVED.value,
    CaseStatus.TRIAGED.value,
    CaseStatus.DECIDED.value,
)


class SqlAlchemyDeadlineRepository:
    """The deadline marks of cases, in the caller's transaction; it never commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_candidates(self, limit: int) -> Sequence[UUID]:
        rows = await self._session.execute(
            select(C.id)
            .where(
                C.status.in_(_UNANSWERED),
                ~and_(
                    C.status == CaseStatus.DECIDED.value,
                    C.kind.in_([kind.value for kind in NO_REPLY_KINDS]),
                ),
                or_(C.deadline_alerted_at.is_(None), C.overdue_at.is_(None)),
            )
            .order_by(C.due_at, C.id)
            .limit(limit)
        )
        return list(rows.scalars())

    async def lock_case(self, case_id: UUID) -> DeadlineCase | None:
        model = (
            await self._session.execute(select(C).where(C.id == case_id).with_for_update())
        ).scalar_one_or_none()
        if model is None:
            return None
        return DeadlineCase(
            id=model.id,
            case_number=model.case_number,
            kind=CaseKind(model.kind),
            status=CaseStatus(model.status),
            received_at=model.received_at,
            due_at=model.due_at,
            review_due_at=model.review_due_at,
            alerted=model.deadline_alerted_at is not None,
            overdue=model.overdue_at is not None,
        )

    async def mark(
        self, case_id: UUID, *, alerted_at: datetime | None, overdue_at: datetime | None
    ) -> None:
        values: dict[str, datetime] = {}
        if alerted_at is not None:
            values["deadline_alerted_at"] = alerted_at
        if overdue_at is not None:
            values["overdue_at"] = overdue_at
        if values:
            await self._session.execute(update(C).where(C.id == case_id).values(**values))
