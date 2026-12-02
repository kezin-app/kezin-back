from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.common.admin.paging import sort_admin_query
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.audits.domain.entities import (
    AccessEntryFields,
    AccessEntryFilter,
    ActionEntryFields,
    ActionEntryFilter,
    ActionEntryRecord,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import (
    AuditAccessEntryModel,
    AuditActionEntryModel,
)

ACTION = AuditActionEntryModel
ACCESS = AuditAccessEntryModel


def _action_where(statement: Select[Any], entry_filter: ActionEntryFilter) -> Select[Any]:
    conditions = {
        ACTION.actor_id: entry_filter.actor_id,
        ACTION.action: entry_filter.action,
        ACTION.module: entry_filter.module,
        ACTION.object_type: entry_filter.object_type,
        ACTION.object_id: entry_filter.object_id,
        ACTION.case_id: entry_filter.case_id,
        ACTION.is_emergency: entry_filter.is_emergency,
    }
    for column, value in conditions.items():
        if value is not None:
            statement = statement.where(column == value)
    if entry_filter.occurred_from is not None:
        statement = statement.where(ACTION.occurred_at >= entry_filter.occurred_from)
    if entry_filter.occurred_to is not None:
        statement = statement.where(ACTION.occurred_at <= entry_filter.occurred_to)
    return statement


def _access_where(statement: Select[Any], entry_filter: AccessEntryFilter) -> Select[Any]:
    conditions = {
        ACCESS.actor_id: entry_filter.actor_id,
        ACCESS.object_type: entry_filter.object_type,
        ACCESS.object_id: entry_filter.object_id,
        ACCESS.access_kind: entry_filter.access_kind,
    }
    for column, value in conditions.items():
        if value is not None:
            statement = statement.where(column == value)
    if entry_filter.occurred_from is not None:
        statement = statement.where(ACCESS.occurred_at >= entry_filter.occurred_from)
    if entry_filter.occurred_to is not None:
        statement = statement.where(ACCESS.occurred_at <= entry_filter.occurred_to)
    return statement


def _params(limit: int, sort_key: str, sorting_method: SortingMethod) -> PaginationParams:
    return PaginationParams(
        page_number=1, limit=limit, sorting_method=sorting_method, sort_key=sort_key
    )


def _action_record(row: AuditActionEntryModel) -> ActionEntryRecord:
    return ActionEntryRecord(
        entry=ActionEntryFields(
            id=row.id,
            occurred_at=row.occurred_at,
            actor_kind=row.actor_kind,
            actor_id=row.actor_id,
            actor_role=row.actor_role,
            session_id=row.session_id,
            is_emergency=row.is_emergency,
            action=row.action,
            module=row.module,
            object_type=row.object_type,
            object_id=row.object_id,
            case_id=row.case_id,
            rule_code=row.rule_code,
            reason=row.reason,
            evidence_ref=row.evidence_ref,
            authority_order_ref=row.authority_order_ref,
            details=row.details,
            request_id=row.request_id,
        ),
        entry_hash=row.entry_hash,
    )


def _access_fields(row: AuditAccessEntryModel) -> AccessEntryFields:
    return AccessEntryFields(
        id=row.id,
        occurred_at=row.occurred_at,
        actor_id=row.actor_id,
        actor_role=row.actor_role,
        is_emergency=row.is_emergency,
        access_kind=row.access_kind,
        object_type=row.object_type,
        object_id=row.object_id,
        reason=row.reason,
        case_id=row.case_id,
        details=row.details,
        purge_after=row.purge_after,
    )


class SqlAlchemyAuditReadRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_action_entries(
        self,
        entry_filter: ActionEntryFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> Sequence[ActionEntryRecord]:
        statement = sort_admin_query(
            _action_where(select(ACTION), entry_filter),
            _params(limit, sort_key, sorting_method),
            {"occurred_at": ACTION.occurred_at},
            tie_breakers=(ACTION.seq,),
        )
        rows = await self._session.scalars(statement.offset(offset).limit(limit))
        return [_action_record(row) for row in rows]

    async def count_action_entries(self, entry_filter: ActionEntryFilter) -> int:
        statement = _action_where(select(func.count()).select_from(ACTION), entry_filter)
        return int(await self._session.scalar(statement) or 0)

    async def get_action_entry(self, entry_id: UUID) -> ActionEntryRecord | None:
        row = await self._session.get(ACTION, entry_id)
        return None if row is None else _action_record(row)

    async def list_access_entries(
        self,
        entry_filter: AccessEntryFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> Sequence[AccessEntryFields]:
        statement = sort_admin_query(
            _access_where(select(ACCESS), entry_filter),
            _params(limit, sort_key, sorting_method),
            {"occurred_at": ACCESS.occurred_at},
            tie_breakers=(ACCESS.id,),
        )
        rows = await self._session.scalars(statement.offset(offset).limit(limit))
        return [_access_fields(row) for row in rows]

    async def count_access_entries(self, entry_filter: AccessEntryFilter) -> int:
        statement = _access_where(select(func.count()).select_from(ACCESS), entry_filter)
        return int(await self._session.scalar(statement) or 0)
