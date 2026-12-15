from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.requests.domain.entities import Request
from app.modules.requests.domain.enums import RequestStatus, RequestType, StatusDetail
from app.modules.requests.infrastructure.persistence.sqlalchemy_models import (
    RequestModel,
    RequestTimelineEntryModel,
)
from app.modules.requests.infrastructure.persistence.sqlalchemy_request_repository import (
    request_from_model,
)


class SqlAlchemyRequestProjectionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_for_update(self, request_id: UUID) -> Request | None:
        model = (
            await self._session.execute(
                select(RequestModel).where(RequestModel.id == request_id).with_for_update()
            )
        ).scalar_one_or_none()
        return None if model is None else request_from_model(model)

    async def delete_for_user(self, user_id: UUID) -> int:
        result = await self._session.execute(
            delete(RequestModel).where(RequestModel.user_id == user_id)
        )
        return result.rowcount  # type: ignore[attr-defined]

    async def purge_completed(self, before: datetime, *, limit: int) -> int:
        batch = (
            select(RequestModel.id)
            .where(RequestModel.completed_at < before)
            .order_by(RequestModel.completed_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .scalar_subquery()
        )
        result = await self._session.execute(delete(RequestModel).where(RequestModel.id.in_(batch)))
        return result.rowcount  # type: ignore[attr-defined]

    async def find_appeal_by_decision(self, decision_id: UUID) -> Request | None:
        model = (
            await self._session.execute(
                select(RequestModel)
                .where(
                    RequestModel.type == RequestType.APPEAL.value,
                    RequestModel.decision_id == decision_id,
                )
                .order_by(RequestModel.created_at.desc())
                .limit(1)
                .with_for_update()
            )
        ).scalar_one_or_none()
        return None if model is None else request_from_model(model)

    async def insert(self, request: Request) -> None:
        self._session.add(
            RequestModel(
                id=request.id,
                user_id=request.user_id,
                type=request.type.value,
                status=request.status.value,
                status_detail=request.status_detail.value,
                subject_kind=request.subject_kind.value,
                subject_event_id=request.subject_event_id,
                subject_event_title=request.subject_event_title,
                case_number=request.case_number,
                report_target_type=request.report_target_type,
                report_category=request.report_category,
                deadline_at=request.deadline_at,
                reason_code=request.reason_code,
                reply_outcome=None
                if request.reply_outcome is None
                else request.reply_outcome.value,
                appeal_until=request.appeal_until,
                link_expires_at=request.link_expires_at,
                join_request_id=request.join_request_id,
                case_id=request.case_id,
                decision_id=request.decision_id,
                export_id=request.export_id,
                source_aggregate_seq=request.source_aggregate_seq,
                source_updated_at=request.source_updated_at,
                created_at=request.created_at,
                updated_at=request.updated_at,
                completed_at=request.completed_at,
            )
        )
        await self._session.flush()

    async def update(
        self,
        request_id: UUID,
        *,
        status: RequestStatus,
        status_detail: StatusDetail,
        reason_code: str | None,
        source_aggregate_seq: int,
        source_updated_at: datetime,
        updated_at: datetime,
        completed_at: datetime | None,
        **fields: object,
    ) -> None:
        values: dict[str, object] = {
            "status": status.value,
            "status_detail": status_detail.value,
            "reason_code": reason_code,
            "source_aggregate_seq": source_aggregate_seq,
            "source_updated_at": source_updated_at,
            "updated_at": updated_at,
            **fields,
        }
        if completed_at is not None:
            values["completed_at"] = completed_at
        await self._session.execute(
            update(RequestModel).where(RequestModel.id == request_id).values(**values)
        )

    async def add_timeline_entry(
        self,
        request_id: UUID,
        *,
        status_detail: StatusDetail,
        note_code: str | None,
        occurred_at: datetime,
        source_outbox_id: UUID,
    ) -> None:
        await self._session.execute(
            insert(RequestTimelineEntryModel)
            .values(
                request_id=request_id,
                status_detail=status_detail.value,
                note_code=note_code,
                occurred_at=occurred_at,
                source_outbox_id=source_outbox_id,
            )
            .on_conflict_do_nothing(index_elements=["source_outbox_id"])
        )
