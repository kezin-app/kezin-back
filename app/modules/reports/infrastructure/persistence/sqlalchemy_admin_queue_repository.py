from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.common.admin.paging import sort_admin_query
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.reports.domain.entities import (
    AdminCaseFilter,
    AdminCaseListEntry,
    AdminQueueEntry,
    AdminQueueFilter,
)
from app.modules.reports.domain.enums import (
    CaseKind,
    CaseOutcome,
    CaseStatus,
    Category,
    EventReviewReason,
    GroupKind,
    QueueItemKind,
    Severity,
    TargetType,
)
from app.modules.reports.domain.rules.case_reply import NO_REPLY_KINDS
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ReportCaseGroupModel,
    ReportCaseModel,
    ReportTargetSnapshotModel,
)

QUEUE_STATUSES = (CaseStatus.RECEIVED, CaseStatus.TRIAGED, CaseStatus.DECIDED)


class SqlAlchemyAdminQueueRepository:
    """Read side of `admin_reports_list_queue` and `admin_reports_list_cases`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_queue(
        self,
        filters: AdminQueueFilter,
        *,
        now: datetime,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[AdminQueueEntry], int]:
        model = ReportCaseModel
        legal_due = func.coalesce(model.review_due_at, model.due_at)
        partition = func.coalesce(model.group_id, model.id)
        statuses = [status.value for status in QUEUE_STATUSES]
        if filters.statuses:
            statuses = [s.value for s in filters.statuses if s in QUEUE_STATUSES]
        conditions: list[Any] = [
            model.status.in_(statuses),
            ~and_(
                model.status == CaseStatus.DECIDED.value,
                model.kind.in_([kind.value for kind in NO_REPLY_KINDS]),
            ),
        ]
        if filters.case_kinds:
            conditions.append(model.kind.in_([kind.value for kind in filters.case_kinds]))
        if filters.severities:
            conditions.append(model.severity.in_([item.value for item in filters.severities]))
        if filters.assignee_staff_id is not None:
            conditions.append(model.assignee_staff_id == filters.assignee_staff_id)
        if filters.unassigned:
            conditions.append(model.assignee_staff_id.is_(None))
        if filters.overdue_only:
            conditions.append(legal_due < now)
        member_count = func.count().over(partition_by=partition)
        item_kind = case(
            (ReportCaseGroupModel.kind == GroupKind.INVITATION_SENDER.value, "invitation_file"),
            (and_(model.group_id.is_not(None), member_count > 1), "case_group"),
            else_="case",
        )
        inner = (
            select(
                model.id.label("case_id"),
                model.group_id.label("group_id"),
                model.case_number,
                model.kind,
                model.target_type,
                model.category,
                model.severity,
                model.status,
                model.created_at,
                model.target_due_at,
                model.triage_due_at,
                model.deadline_alerted_at,
                model.overdue_at,
                model.assignee_staff_id,
                model.target_owner_user_id,
                ReportTargetSnapshotModel.title.label("title"),
                ReportTargetSnapshotModel.payload.label("snapshot_payload"),
                ReportCaseGroupModel.subject_user_id.label("group_subject"),
                legal_due.label("legal_due_at"),
                item_kind.label("item_kind"),
                member_count.label("reports_count"),
                func.row_number()
                .over(partition_by=partition, order_by=(legal_due, model.id))
                .label("position_in_entry"),
                func.min(model.severity).over(partition_by=partition).label("entry_severity"),
                func.min(model.target_due_at)
                .over(partition_by=partition)
                .label("entry_target_due_at"),
                func.min(model.created_at).over(partition_by=partition).label("entry_created_at"),
            )
            .select_from(model)
            .outerjoin(ReportCaseGroupModel, ReportCaseGroupModel.id == model.group_id)
            .outerjoin(ReportTargetSnapshotModel, ReportTargetSnapshotModel.id == model.snapshot_id)
            .where(*conditions)
            .subquery()
        )
        statement = select(inner).where(inner.c.position_in_entry == 1)
        if filters.item_kind is not None:
            statement = statement.where(inner.c.item_kind == filters.item_kind.value)
        total = (
            await self._session.execute(select(func.count()).select_from(statement.subquery()))
        ).scalar_one()
        sort_columns = {
            "legal_due_at": inner.c.legal_due_at,
            "target_due_at": inner.c.entry_target_due_at,
            "created_at": inner.c.entry_created_at,
            "severity": inner.c.entry_severity,
        }
        ordered = sort_admin_query(
            statement,
            _params(offset, limit, sort_key, sorting_method),
            sort_columns,
            tie_breakers=(inner.c.case_id,),
        )
        rows = (await self._session.execute(ordered.offset(offset).limit(limit))).all()
        return [_queue_entry(row) for row in rows], total

    async def list_cases(
        self,
        filters: AdminCaseFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[AdminCaseListEntry], int]:
        model = ReportCaseModel
        conditions: list[Any] = []
        if filters.case_number is not None:
            conditions.append(model.case_number == filters.case_number)
        if filters.reporter_user_id is not None:
            conditions.append(model.reporter_user_id == filters.reporter_user_id)
        if filters.target_owner_user_id is not None:
            conditions.append(model.target_owner_user_id == filters.target_owner_user_id)
        if filters.target_type is not None:
            conditions.append(model.target_type == filters.target_type.value)
        if filters.target_id is not None:
            conditions.append(model.target_id == filters.target_id)
        if filters.kind is not None:
            conditions.append(model.kind == filters.kind.value)
        if filters.status is not None:
            conditions.append(model.status == filters.status.value)
        if filters.is_bad_faith is not None:
            conditions.append(model.is_bad_faith == filters.is_bad_faith)
        if filters.case_group_id is not None:
            conditions.append(model.group_id == filters.case_group_id)
        base: Select[Any] = select(model, ReportTargetSnapshotModel.title)  # type: ignore[assignment]
        base = base.outerjoin(
            ReportTargetSnapshotModel, ReportTargetSnapshotModel.id == model.snapshot_id
        ).where(*conditions)
        total = (
            await self._session.execute(select(func.count()).select_from(model).where(*conditions))
        ).scalar_one()
        ordered = sort_admin_query(
            base,
            _params(offset, limit, sort_key, sorting_method),
            {"created_at": model.created_at, "due_at": model.due_at},
            tie_breakers=(model.id,),
        )
        rows = (await self._session.execute(ordered.offset(offset).limit(limit))).all()
        return [case_list_entry(row[0], row[1]) for row in rows], total


def _params(
    offset: int, limit: int, sort_key: str, sorting_method: SortingMethod
) -> PaginationParams:
    return PaginationParams(
        page_number=offset // limit + 1,
        limit=limit,
        sorting_method=sorting_method,
        sort_key=sort_key,
    )


def _queue_entry(row: Any) -> AdminQueueEntry:
    kind = QueueItemKind(row.item_kind)
    is_single = kind is QueueItemKind.CASE
    return AdminQueueEntry(
        item_kind=kind,
        case_id=row.case_id if is_single else None,
        case_group_id=None if is_single else row.group_id,
        case_number=row.case_number if is_single else None,
        case_kind=CaseKind(row.kind),
        title=row.title,
        subject_user_id=row.group_subject if row.group_subject else row.target_owner_user_id,
        target_type=TargetType(row.target_type),
        category=None if row.category is None else Category(row.category),
        severity=None if row.entry_severity is None else Severity(row.entry_severity),
        status=CaseStatus(row.status),
        reports_count=row.reports_count,
        created_at=row.entry_created_at,
        legal_due_at=row.legal_due_at,
        target_due_at=row.entry_target_due_at,
        triage_due_at=row.triage_due_at,
        deadline_alerted_at=row.deadline_alerted_at,
        overdue_at=row.overdue_at,
        assignee_staff_id=row.assignee_staff_id,
        review_reasons=_review_reasons(row),
    )


def _review_reasons(row: Any) -> tuple[EventReviewReason, ...]:
    if row.kind != CaseKind.EVENT_REVIEW.value or row.snapshot_payload is None:
        return ()
    stored = row.snapshot_payload.get("reasons", [])
    return tuple(EventReviewReason(value) for value in stored if value in EventReviewReason)


def case_list_entry(model: ReportCaseModel, title: str | None) -> AdminCaseListEntry:
    return AdminCaseListEntry(
        case_id=model.id,
        case_number=model.case_number,
        case_group_id=model.group_id,
        kind=CaseKind(model.kind),
        status=CaseStatus(model.status),
        outcome=None if model.outcome is None else CaseOutcome(model.outcome),
        category=None if model.category is None else Category(model.category),
        severity=None if model.severity is None else Severity(model.severity),
        target_type=TargetType(model.target_type),
        target_id=model.target_id,
        target_title=title,
        reporter_user_id=model.reporter_user_id,
        target_owner_user_id=model.target_owner_user_id,
        is_bad_faith=model.is_bad_faith,
        created_at=model.created_at,
        due_at=model.due_at,
    )
