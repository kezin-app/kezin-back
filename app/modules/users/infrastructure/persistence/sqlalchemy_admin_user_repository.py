from collections.abc import Collection, Mapping, Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination.schemas import SortingMethod
from app.common.pagination.sqlalchemy import apply_sorting
from app.modules.users.domain.entities import (
    AdminLegalHoldRecord,
    AdminUserRecord,
    AdminUserRow,
    AdminUserSearch,
    StaffRef,
)
from app.modules.users.domain.enums import (
    CommercialSetBy,
    InterfaceLanguage,
    UserRole,
    UserStatus,
)
from app.modules.users.domain.interfaces.repositories import AdminUserRepository
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserLegalHoldModel,
    UserModel,
)

# Sort keys of `admin_users_list_users` (users.admin.yaml); any other key is INVALID_SORT_KEY.
_USER_LIST_SORT_COLUMNS = {
    "created_at": UserModel.created_at,
    "display_name": UserModel.display_name,
    "status": UserModel.status,
}


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _user_row(model: UserModel) -> AdminUserRow:
    return AdminUserRow(
        user_id=model.id,
        role=UserRole(model.role),
        status=UserStatus(model.status),
        display_name=model.display_name,
        avatar_media_id=model.avatar_media_id,
        created_at=model.created_at,
    )


def _user_record(model: UserModel) -> AdminUserRecord:
    return AdminUserRecord(
        user_id=model.id,
        role=UserRole(model.role),
        status=UserStatus(model.status),
        status_until=model.status_until,
        status_reason_code=model.status_reason_code,
        status_case_id=model.status_case_id,
        display_name=model.display_name,
        avatar_media_id=model.avatar_media_id,
        cover_media_id=model.cover_media_id,
        city_id=model.city_id,
        interface_language=InterfaceLanguage(model.interface_language),
        is_commercial=model.is_commercial,
        commercial_set_by=(
            None if model.commercial_set_by is None else CommercialSetBy(model.commercial_set_by)
        ),
        deletion_due_on=model.deletion_due_on,
        created_at=model.created_at,
    )


def _legal_hold_record(model: UserLegalHoldModel) -> AdminLegalHoldRecord:
    return AdminLegalHoldRecord(
        id=model.id,
        user_id=model.user_id,
        reason=model.reason,
        case_id=model.case_id,
        placed_by=model.placed_by,
        placed_at=model.placed_at,
        released_at=model.released_at,
        released_by=model.released_by,
    )


class SqlAlchemyAdminUserRepository(AdminUserRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def search_users(
        self,
        search: AdminUserSearch,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[AdminUserRow], int]:
        conditions = [UserModel.role != "user" if search.staff else UserModel.role == "user"]
        if search.user_ids is not None:
            conditions.append(UserModel.id.in_(search.user_ids))
        if search.display_name is not None:
            conditions.append(
                UserModel.display_name.ilike(f"%{_escape_like(search.display_name)}%", escape="\\")
            )
        if search.statuses:
            conditions.append(UserModel.status.in_([status.value for status in search.statuses]))
        ordered = apply_sorting(
            select(UserModel).where(*conditions),
            sort_key=sort_key,
            sorting_method=sorting_method,
            sort_columns=_USER_LIST_SORT_COLUMNS,
        )
        tie_breaker = (
            UserModel.id.asc() if sorting_method is SortingMethod.ASC else UserModel.id.desc()
        )
        result = await self._session.execute(
            ordered.order_by(tie_breaker).offset(offset).limit(limit)
        )
        total = await self._session.scalar(
            select(func.count()).select_from(UserModel).where(*conditions)
        )
        return [_user_row(model) for model in result.scalars()], int(total or 0)

    async def get_user_record(self, user_id: UUID) -> AdminUserRecord | None:
        model = await self._session.get(UserModel, user_id, populate_existing=True)
        return None if model is None else _user_record(model)

    async def list_legal_holds(self, user_id: UUID) -> Sequence[AdminLegalHoldRecord]:
        result = await self._session.execute(
            select(UserLegalHoldModel)
            .where(UserLegalHoldModel.user_id == user_id)
            .order_by(UserLegalHoldModel.placed_at.desc(), UserLegalHoldModel.id.desc())
        )
        return [_legal_hold_record(model) for model in result.scalars()]

    async def get_staff_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, StaffRef]:
        requested = set(user_ids)
        if not requested:
            return {}
        result = await self._session.execute(
            select(UserModel.id, UserModel.display_name, UserModel.role).where(
                UserModel.id.in_(requested)
            )
        )
        return {
            row.id: StaffRef(user_id=row.id, display_name=row.display_name, role=UserRole(row.role))
            for row in result
        }
