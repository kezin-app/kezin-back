from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.app_configs.application.use_cases.get_config import GetConfigUseCase
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAppConfigRepository,
)


def get_config_use_case(session: AsyncSession = Depends(get_db)) -> GetConfigUseCase:
    return GetConfigUseCase(SqlAlchemyAppConfigRepository(session))


GetConfigUseCaseDep = Annotated[GetConfigUseCase, Depends(get_config_use_case)]
