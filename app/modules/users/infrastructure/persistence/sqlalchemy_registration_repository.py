from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.domain.entities import (
    NewAppUser,
)
from app.modules.users.domain.enums import (
    InterfaceLanguage,
    UserRole,
)
from app.modules.users.domain.interfaces.repositories import (
    RegistrationRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserModel,
)


class SqlAlchemyRegistrationRepository(RegistrationRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_app_user(self, user: NewAppUser, now: datetime) -> UUID:
        user_id = uuid4()
        await self._session.execute(
            insert(UserModel).values(
                id=user_id,
                role=UserRole.USER.value,
                display_name=user.display_name,
                date_of_birth=user.date_of_birth,
                city_id=user.city_id,
                interest_ids=list(user.interest_ids),
                interface_language=InterfaceLanguage.SYSTEM.value,
                effective_language=user.effective_language,
                created_at=now,
                updated_at=now,
            )
        )
        return user_id
