from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.requests.domain.entities import Request, TimelineEntry
from app.modules.requests.domain.enums import (
    ReplyOutcome,
    RequestStatus,
    RequestType,
    StatusDetail,
    SubjectKind,
)
from app.modules.requests.infrastructure.persistence.sqlalchemy_models import (
    RequestModel,
    RequestTimelineEntryModel,
)

SORT_COLUMNS = {"created_at": RequestModel.created_at, "updated_at": RequestModel.updated_at}


def request_from_model(model: RequestModel) -> Request:
    return Request(
        id=model.id,
        user_id=model.user_id,
        type=RequestType(model.type),
        status=RequestStatus(model.status),
        status_detail=StatusDetail(model.status_detail),
        subject_kind=SubjectKind(model.subject_kind),
        subject_event_id=model.subject_event_id,
        subject_event_title=model.subject_event_title,
        case_number=model.case_number,
        report_target_type=model.report_target_type,
        report_category=model.report_category,
        deadline_at=model.deadline_at,
        reason_code=model.reason_code,
        reply_outcome=None if model.reply_outcome is None else ReplyOutcome(model.reply_outcome),
        appeal_until=model.appeal_until,
        link_expires_at=model.link_expires_at,
        join_request_id=model.join_request_id,
        case_id=model.case_id,
        decision_id=model.decision_id,
        export_id=model.export_id,
        source_aggregate_seq=model.source_aggregate_seq,
        source_updated_at=model.source_updated_at,
        created_at=model.created_at,
        updated_at=model.updated_at,
        completed_at=model.completed_at,
    )


class SqlAlchemyRequestRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_user(
        self,
        user_id: UUID,
        *,
        active: bool | None,
        request_type: RequestType | None,
        sort_key: str,
        descending: bool,
        offset: int,
        limit: int,
        completed_after: datetime,
    ) -> tuple[Sequence[Request], int]:
        under_review = RequestStatus.UNDER_REVIEW.value
        conditions = [
            RequestModel.user_id == user_id,
            or_(RequestModel.completed_at.is_(None), RequestModel.completed_at >= completed_after),
        ]
        if active is True:
            conditions.append(RequestModel.status == under_review)
        elif active is False:
            conditions.append(RequestModel.status != under_review)
        if request_type is not None:
            conditions.append(RequestModel.type == request_type.value)
        column = SORT_COLUMNS[sort_key]
        order = column.desc() if descending else column.asc()
        total = (
            await self._session.execute(
                select(func.count()).select_from(RequestModel).where(*conditions)
            )
        ).scalar_one()
        rows = await self._session.execute(
            select(RequestModel)
            .where(*conditions)
            .order_by(order, RequestModel.id)
            .offset(offset)
            .limit(limit)
        )
        return [request_from_model(model) for model in rows.scalars()], total

    async def count_active(self, user_id: UUID) -> int:
        return (
            await self._session.execute(
                select(func.count()).where(
                    RequestModel.user_id == user_id,
                    RequestModel.status == RequestStatus.UNDER_REVIEW.value,
                )
            )
        ).scalar_one()

    async def get_for_user(self, request_id: UUID, user_id: UUID) -> Request | None:
        model = (
            await self._session.execute(
                select(RequestModel).where(
                    RequestModel.id == request_id, RequestModel.user_id == user_id
                )
            )
        ).scalar_one_or_none()
        return None if model is None else request_from_model(model)

    async def list_timeline(self, request_id: UUID) -> Sequence[TimelineEntry]:
        rows = await self._session.execute(
            select(RequestTimelineEntryModel)
            .where(RequestTimelineEntryModel.request_id == request_id)
            .order_by(RequestTimelineEntryModel.occurred_at, RequestTimelineEntryModel.id)
        )
        return [
            TimelineEntry(
                status_detail=StatusDetail(row.status_detail),
                note_code=row.note_code,
                occurred_at=row.occurred_at,
            )
            for row in rows.scalars()
        ]
