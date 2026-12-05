from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import get_push_token_cipher
from app.modules.notifications.application.use_cases.delete_push_token import (
    DeletePushTokenUseCase,
)
from app.modules.notifications.application.use_cases.get_settings import GetSettingsUseCase
from app.modules.notifications.application.use_cases.register_push_token import (
    RegisterPushTokenUseCase,
)
from app.modules.notifications.application.use_cases.update_settings import UpdateSettingsUseCase
from app.modules.notifications.domain.interfaces.integrations import PushTokenCipher
from app.modules.notifications.infrastructure.integrations.sha256_push_token_hasher import (
    Sha256PushTokenHasher,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_push_token_repository import (
    SqlAlchemyPushTokenRepository,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_setting_repository import (
    SqlAlchemySettingRepository,
)


def get_settings_use_case(session: AsyncSession = Depends(get_db)) -> GetSettingsUseCase:
    return GetSettingsUseCase(SqlAlchemySettingRepository(session))


GetSettingsUseCaseDep = Annotated[GetSettingsUseCase, Depends(get_settings_use_case)]


def update_settings_use_case(session: AsyncSession = Depends(get_db)) -> UpdateSettingsUseCase:
    return UpdateSettingsUseCase(
        SqlAlchemySettingRepository(session), SqlAlchemyUnitOfWork(session)
    )


UpdateSettingsUseCaseDep = Annotated[UpdateSettingsUseCase, Depends(update_settings_use_case)]


def register_push_token_use_case(
    session: AsyncSession = Depends(get_db),
    cipher: PushTokenCipher = Depends(get_push_token_cipher),
) -> RegisterPushTokenUseCase:
    return RegisterPushTokenUseCase(
        SqlAlchemyPushTokenRepository(session),
        cipher,
        Sha256PushTokenHasher(),
        SqlAlchemyUnitOfWork(session),
    )


RegisterPushTokenUseCaseDep = Annotated[
    RegisterPushTokenUseCase, Depends(register_push_token_use_case)
]


def delete_push_token_use_case(session: AsyncSession = Depends(get_db)) -> DeletePushTokenUseCase:
    return DeletePushTokenUseCase(
        SqlAlchemyPushTokenRepository(session), SqlAlchemyUnitOfWork(session)
    )


DeletePushTokenUseCaseDep = Annotated[DeletePushTokenUseCase, Depends(delete_push_token_use_case)]
