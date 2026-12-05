from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.common.admin.paging import sort_admin_query
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.reports.domain.entities import AdminActionFilter, AdminActionRecord
from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
    LiftReason,
    RestrictionKind,
    Severity,
    TargetType,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ModerationActionModel,
)


def admin_action_select() -> Any:
    """The action columns with the id of the `restore` row that reverts each one."""
    return _select_with(aliased(ModerationActionModel))


def _select_with(reverter: Any) -> Any:
    return select(ModerationActionModel, reverter.id.label("reverted_by_action_id")).outerjoin(
        reverter,
        and_(
            reverter.reverts_action_id == ModerationActionModel.id,
            reverter.action_type == ActionType.RESTORE.value,
        ),
    )


def _status_condition(status: str, reverter: Any, now: datetime) -> ColumnElement[bool]:
    """SQL of the derived status (`admin_action_status.action_status`)."""
    model = ModerationActionModel
    if status == "reverted":
        return reverter.id.is_not(None)
    live = reverter.id.is_(None)
    if status == "scheduled":
        return and_(live, model.starts_at > now)
    started = and_(live, model.starts_at <= now)
    if status == "ended":
        return and_(started, model.ends_at.is_not(None), model.ends_at <= now)
    return and_(started, or_(model.ends_at.is_(None), model.ends_at > now))


def admin_action_record(
    model: ModerationActionModel, reverted_by: UUID | None
) -> AdminActionRecord:
    return AdminActionRecord(
        id=model.id,
        case_id=model.case_id,
        group_id=model.group_id,
        actor_kind=ActorKind(model.actor_kind),
        actor_staff_id=model.actor_staff_id,
        action_type=ActionType(model.action_type),
        restriction_kind=(
            None if model.restriction_kind is None else RestrictionKind(model.restriction_kind)
        ),
        target_type=TargetType(model.target_type),
        target_id=model.target_id,
        subject_user_id=model.subject_user_id,
        rule_code=model.rule_code,
        reason=model.reason,
        severity=None if model.severity is None else Severity(model.severity),
        is_interim=model.is_interim,
        is_suspected_minor=model.is_suspected_minor,
        age_check_due_at=model.age_check_due_at,
        age_check_outcome=model.age_check_outcome,
        starts_at=model.starts_at,
        ends_at=model.ends_at,
        appeal_until=model.appeal_until,
        reverts_action_id=model.reverts_action_id,
        reverted_by_action_id=reverted_by,
        automated_decision_id=model.automated_decision_id,
        evidence_ref=model.evidence_ref,
        authority_order_ref=model.authority_order_ref,
        expected_target_state=model.expected_target_state,
        review_round=model.review_round,
        restore_reason=None if model.restore_reason is None else LiftReason(model.restore_reason),
        rejected_at=model.rejected_at,
        rejection_reason=model.rejection_reason,
        created_at=model.created_at,
    )


class SqlAlchemyAdminActionRepository:
    """Read side of the staff action views."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_case(self, case_id: UUID) -> Sequence[AdminActionRecord]:
        model = ModerationActionModel
        rows = await self._session.execute(
            admin_action_select()
            .where(model.case_id == case_id)
            .order_by(model.created_at, model.id)
        )
        return [admin_action_record(row[0], row[1]) for row in rows.all()]

    async def get(self, action_id: UUID) -> AdminActionRecord | None:
        row = (
            await self._session.execute(
                admin_action_select().where(ModerationActionModel.id == action_id)
            )
        ).first()
        return None if row is None else admin_action_record(row[0], row[1])

    async def list_actions(
        self,
        filters: AdminActionFilter,
        *,
        now: datetime,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[AdminActionRecord], int]:
        model = ModerationActionModel
        reverter = aliased(ModerationActionModel)
        conditions: list[Any] = []
        if filters.subject_user_id is not None:
            conditions.append(model.subject_user_id == filters.subject_user_id)
        if filters.case_id is not None:
            conditions.append(model.case_id == filters.case_id)
        if filters.target_type is not None:
            conditions.append(model.target_type == filters.target_type.value)
        if filters.target_id is not None:
            conditions.append(model.target_id == filters.target_id)
        if filters.action_type is not None:
            conditions.append(model.action_type == filters.action_type.value)
        if filters.status is not None:
            conditions.append(_status_condition(filters.status, reverter, now))
        base = _select_with(reverter).where(*conditions)
        ordered = sort_admin_query(
            base,
            PaginationParams(
                page_number=offset // limit + 1,
                limit=limit,
                sorting_method=sorting_method,
                sort_key=sort_key,
            ),
            {"created_at": model.created_at},
            tie_breakers=(model.id,),
        )
        total = (
            await self._session.execute(select(func.count()).select_from(base.subquery()))
        ).scalar_one()
        rows = (await self._session.execute(ordered.offset(offset).limit(limit))).all()
        return [admin_action_record(row[0], row[1]) for row in rows], total
