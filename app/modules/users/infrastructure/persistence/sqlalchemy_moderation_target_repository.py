from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.domain.entities import AppProfile
from app.modules.users.domain.interfaces.repositories import (
    ModerationTargetRepository,
    ProfileMediaKind,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_account_repository import (
    SqlAlchemyAccountRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel


class SqlAlchemyModerationTargetRepository(ModerationTargetRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._accounts = SqlAlchemyAccountRepository(session)

    async def get_profile(self, user_id: UUID) -> AppProfile | None:
        return await self._accounts.get_profile(user_id)

    async def get_profile_by_media(
        self, media_id: UUID, kind: ProfileMediaKind
    ) -> AppProfile | None:
        column = (
            UserModel.avatar_media_id
            if kind is ProfileMediaKind.AVATAR
            else UserModel.cover_media_id
        )
        # A media object belongs to one profile; `id` makes the pick stable if it ever did not.
        user_id = await self._session.scalar(
            select(UserModel.id).where(column == media_id).order_by(UserModel.id).limit(1)
        )
        return None if user_id is None else await self._accounts.get_profile(user_id)
