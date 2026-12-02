from collections.abc import Collection, Mapping, Sequence
from datetime import date
from typing import Any, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select, func

from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import SortingMethod
from app.modules.users.domain.entities import AccountDeletion, HoldLabel
from app.modules.users.domain.enums import DeletionStatus
from app.modules.users.domain.interfaces.repositories import AdminDeletionRepository
from app.modules.users.infrastructure.persistence.sqlalchemy_account_deletion_repository import (
    _deletion_entity,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserDeletionModel,
    UserLegalHoldModel,
)

# Sort keys of `admin_users_list_account_deletions` (users.admin.yaml); any other key is
# INVALID_SORT_KEY.
_SORT_COLUMNS = {
    "due_on": UserDeletionModel.due_on,
    "requested_at": UserDeletionModel.requested_at,
}


class SqlAlchemyAdminDeletionRepository(AdminDeletionRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_deletions(
        self,
        *,
        status: DeletionStatus | None,
        due_soon: bool | None,
        due_soon_until: date,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[AccountDeletion], int]:
        column = _SORT_COLUMNS.get(sort_key)
        if column is None:
            raise InvalidSortKeyError(sort_key, sorted(_SORT_COLUMNS))
        conditions: list[Any] = []
        if status is not None:
            conditions.append(UserDeletionModel.status == status.value)
        if due_soon is not None:
            soon = (UserDeletionModel.status != DeletionStatus.COMPLETED.value) & (
                UserDeletionModel.due_on <= due_soon_until
            )
            conditions.append(soon if due_soon else ~soon)
        direction = column.asc() if sorting_method is SortingMethod.ASC else column.desc()
        tie_breaker = (
            UserDeletionModel.id.asc()
            if sorting_method is SortingMethod.ASC
            else UserDeletionModel.id.desc()
        )
        statement = cast("Select[Any]", select(UserDeletionModel).where(*conditions))
        result = await self._session.execute(
            statement.order_by(direction, tie_breaker).offset(offset).limit(limit)
        )
        total = await self._session.scalar(
            select(func.count()).select_from(UserDeletionModel).where(*conditions)
        )
        return [_deletion_entity(row) for row in result.scalars()], int(total or 0)

    async def get_hold_labels(self, hold_ids: Collection[UUID]) -> Mapping[UUID, HoldLabel]:
        requested = set(hold_ids)
        if not requested:
            return {}
        result = await self._session.execute(
            select(UserLegalHoldModel).where(UserLegalHoldModel.id.in_(requested))
        )
        return {
            row.id: HoldLabel(
                hold_id=row.id, scope=row.scope, reason=row.reason, case_id=row.case_id
            )
            for row in result.scalars()
        }
