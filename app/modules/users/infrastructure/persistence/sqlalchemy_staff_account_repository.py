from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.domain.entities import StaffRow
from app.modules.users.domain.enums import UserRole, UserStatus
from app.modules.users.domain.interfaces.repositories import StaffAccountRepository
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel


def _staff_row(model: UserModel) -> StaffRow:
    return StaffRow(
        user_id=model.id,
        role=UserRole(model.role),
        status=UserStatus(model.status),
        display_name=model.display_name,
        authorization_version=model.authorization_version,
        created_at=model.created_at,
    )


class SqlAlchemyStaffAccountRepository(StaffAccountRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_staff_rows(self) -> Sequence[StaffRow]:
        result = await self._session.execute(
            select(UserModel)
            .where(UserModel.role != UserRole.USER.value)
            .order_by(UserModel.created_at, UserModel.id)
            .execution_options(populate_existing=True)
        )
        return [_staff_row(model) for model in result.scalars()]

    async def lock_staff_rows(self, user_id: UUID) -> Mapping[UUID, StaffRow]:
        result = await self._session.execute(
            select(UserModel)
            .where(or_(UserModel.id == user_id, UserModel.role == UserRole.SUPER_ADMIN.value))
            .order_by(UserModel.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return {model.id: _staff_row(model) for model in result.scalars()}

    async def insert_staff_user(self, role: UserRole, display_name: str, now: datetime) -> StaffRow:
        model = UserModel(
            id=uuid4(),
            role=role.value,
            display_name=display_name,
            authorization_version=1,
            created_at=now,
        )
        self._session.add(model)
        await self._session.flush()
        # The status keeps its column default (`active`); only the status writer sets it.
        await self._session.refresh(model)
        return _staff_row(model)

    async def change_staff_role(self, user_id: UUID, role: UserRole, now: datetime) -> int:
        result = await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(
                role=role.value,
                authorization_version=UserModel.authorization_version + 1,
                updated_at=now,
            )
            .returning(UserModel.authorization_version)
            .execution_options(synchronize_session=False)
        )
        return int(result.scalar_one())
