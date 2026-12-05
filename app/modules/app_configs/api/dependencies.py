from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import get_admin_audit_context
from app.modules.app_configs.application.use_cases.get_config import GetConfigUseCase
from app.modules.app_configs.application.use_cases.get_maintenance import GetMaintenanceUseCase
from app.modules.app_configs.application.use_cases.get_map_config import GetMapConfigUseCase
from app.modules.app_configs.application.use_cases.list_calendar_days import (
    ListCalendarDaysUseCase,
)
from app.modules.app_configs.application.use_cases.list_parameters import ListParametersUseCase
from app.modules.app_configs.application.use_cases.list_versions import ListVersionsUseCase
from app.modules.app_configs.application.use_cases.update_calendar_day import (
    UpdateCalendarDayUseCase,
)
from app.modules.app_configs.application.use_cases.update_maintenance import (
    UpdateMaintenanceUseCase,
)
from app.modules.app_configs.application.use_cases.update_map_config import UpdateMapConfigUseCase
from app.modules.app_configs.application.use_cases.update_parameter import UpdateParameterUseCase
from app.modules.app_configs.application.use_cases.update_version import UpdateVersionUseCase
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_app_calendar_day_repository import (
    SqlAlchemyAdminAppCalendarDayRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_app_parameter_repository import (
    SqlAlchemyAdminAppParameterRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_app_version_repository import (
    SqlAlchemyAdminAppVersionRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_maintenance_window_repository import (
    SqlAlchemyAdminMaintenanceWindowRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_map_config_repository import (
    SqlAlchemyAdminMapConfigRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAppConfigRepository,
)


def get_config_use_case(session: AsyncSession = Depends(get_db)) -> GetConfigUseCase:
    return GetConfigUseCase(SqlAlchemyAppConfigRepository(session))


GetConfigUseCaseDep = Annotated[GetConfigUseCase, Depends(get_config_use_case)]


def list_versions_use_case(session: AsyncSession = Depends(get_db)) -> ListVersionsUseCase:
    return ListVersionsUseCase(SqlAlchemyAdminAppVersionRepository(session))


ListVersionsUseCaseDep = Annotated[ListVersionsUseCase, Depends(list_versions_use_case)]


def update_version_use_case(
    session: AsyncSession = Depends(get_db),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> UpdateVersionUseCase:
    return UpdateVersionUseCase(
        SqlAlchemyAdminAppVersionRepository(session),
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


UpdateVersionUseCaseDep = Annotated[UpdateVersionUseCase, Depends(update_version_use_case)]


def get_map_config_use_case(session: AsyncSession = Depends(get_db)) -> GetMapConfigUseCase:
    return GetMapConfigUseCase(SqlAlchemyAdminMapConfigRepository(session))


GetMapConfigUseCaseDep = Annotated[GetMapConfigUseCase, Depends(get_map_config_use_case)]


def update_map_config_use_case(
    session: AsyncSession = Depends(get_db),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> UpdateMapConfigUseCase:
    return UpdateMapConfigUseCase(
        SqlAlchemyAdminMapConfigRepository(session),
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


UpdateMapConfigUseCaseDep = Annotated[UpdateMapConfigUseCase, Depends(update_map_config_use_case)]


def list_parameters_use_case(session: AsyncSession = Depends(get_db)) -> ListParametersUseCase:
    return ListParametersUseCase(SqlAlchemyAdminAppParameterRepository(session))


ListParametersUseCaseDep = Annotated[ListParametersUseCase, Depends(list_parameters_use_case)]


def update_parameter_use_case(
    session: AsyncSession = Depends(get_db),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> UpdateParameterUseCase:
    return UpdateParameterUseCase(
        SqlAlchemyAdminAppParameterRepository(session),
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


UpdateParameterUseCaseDep = Annotated[UpdateParameterUseCase, Depends(update_parameter_use_case)]


def list_calendar_days_use_case(
    session: AsyncSession = Depends(get_db),
) -> ListCalendarDaysUseCase:
    return ListCalendarDaysUseCase(SqlAlchemyAdminAppCalendarDayRepository(session))


ListCalendarDaysUseCaseDep = Annotated[
    ListCalendarDaysUseCase, Depends(list_calendar_days_use_case)
]


def update_calendar_day_use_case(
    session: AsyncSession = Depends(get_db),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> UpdateCalendarDayUseCase:
    return UpdateCalendarDayUseCase(
        SqlAlchemyAdminAppCalendarDayRepository(session),
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


UpdateCalendarDayUseCaseDep = Annotated[
    UpdateCalendarDayUseCase, Depends(update_calendar_day_use_case)
]


def get_maintenance_use_case(session: AsyncSession = Depends(get_db)) -> GetMaintenanceUseCase:
    return GetMaintenanceUseCase(SqlAlchemyAdminMaintenanceWindowRepository(session))


GetMaintenanceUseCaseDep = Annotated[GetMaintenanceUseCase, Depends(get_maintenance_use_case)]


def update_maintenance_use_case(
    session: AsyncSession = Depends(get_db),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> UpdateMaintenanceUseCase:
    return UpdateMaintenanceUseCase(
        SqlAlchemyAdminMaintenanceWindowRepository(session),
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


UpdateMaintenanceUseCaseDep = Annotated[
    UpdateMaintenanceUseCase, Depends(update_maintenance_use_case)
]
