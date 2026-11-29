from collections.abc import Collection, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import (
    func,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.domain.entities import (
    Person,
)
from app.modules.users.domain.enums import (
    UserRole,
    UserStatus,
)
from app.modules.users.domain.interfaces.repositories import (
    PeopleRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserModel,
)

_PERSON_COLUMNS = (
    UserModel.id,
    UserModel.display_name,
    UserModel.avatar_media_id,
    UserModel.status,
    UserModel.is_commercial,
)


def _person_entity(row: Any) -> Person:
    return Person(
        user_id=row.id,
        display_name=row.display_name,
        avatar_media_id=row.avatar_media_id,
        status=UserStatus(row.status),
        is_commercial=row.is_commercial,
    )


def _escape_like(query: str) -> str:
    return query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class SqlAlchemyPeopleRepository(PeopleRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_people(self, user_ids: Collection[UUID]) -> Sequence[Person]:
        if not user_ids:
            return []
        rows = await self._session.execute(
            select(*_PERSON_COLUMNS).where(UserModel.id.in_(set(user_ids)))
        )
        return [_person_entity(row) for row in rows]

    async def search_people(
        self, query: str, offset: int, limit: int
    ) -> tuple[Sequence[Person], int]:
        if offset < 0 or limit < 1:
            raise ValueError("offset must be >= 0 and limit >= 1")
        query = query.strip()
        if not query:
            return [], 0
        conditions = (
            UserModel.role == UserRole.USER.value,
            UserModel.status == UserStatus.ACTIVE.value,
            UserModel.display_name.ilike(f"%{_escape_like(query)}%", escape="\\"),
        )
        total = await self._session.scalar(
            select(func.count()).select_from(UserModel).where(*conditions)
        )
        rows = await self._session.execute(
            select(*_PERSON_COLUMNS)
            .where(*conditions)
            .order_by(func.similarity(UserModel.display_name, query).desc(), UserModel.id)
            .offset(offset)
            .limit(limit)
        )
        return [_person_entity(row) for row in rows], int(total or 0)
