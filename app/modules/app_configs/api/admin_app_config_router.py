from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Query

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.core.authentication import require_staff_roles
from app.modules.app_configs.api.dependencies import (
    GetMaintenanceUseCaseDep,
    GetMapConfigUseCaseDep,
    ListCalendarDaysUseCaseDep,
    ListParametersUseCaseDep,
    ListVersionsUseCaseDep,
    UpdateCalendarDayUseCaseDep,
    UpdateMaintenanceUseCaseDep,
    UpdateMapConfigUseCaseDep,
    UpdateParameterUseCaseDep,
    UpdateVersionUseCaseDep,
)
from app.modules.app_configs.api.schemas import (
    AdminAppCalendarDay,
    AdminAppCalendarDayPageResponse,
    AdminAppCalendarDayUpdateRequest,
    AdminAppMaintenance,
    AdminAppMaintenanceUpdateRequest,
    AdminAppMapConfig,
    AdminAppMapConfigUpdateRequest,
    AdminAppParameter,
    AdminAppParameterPageResponse,
    AdminAppParameterUpdateRequest,
    AdminAppVersion,
    AdminAppVersionPageResponse,
    AdminAppVersionUpdateRequest,
    ClientPlatform,
)
from app.modules.app_configs.application.dto import CalendarDayFilter

router = APIRouter(prefix="/admin/app-config", tags=["admin_app_configs"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
ConfigReaderDep = Annotated[
    StaffPrincipal,
    Depends(
        require_staff_roles(
            StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR, StaffRole.SUPPORT
        )
    ),
]
ConfigWriterDep = Annotated[
    StaffPrincipal, Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN))
]
VersionListParams = Annotated[
    PaginationParams, Depends(admin_paging("platform", SortingMethod.ASC))
]
ParameterListParams = Annotated[PaginationParams, Depends(admin_paging("key", SortingMethod.ASC))]
CalendarDayListParams = Annotated[PaginationParams, Depends(admin_paging("day", SortingMethod.ASC))]
ParameterKey = Annotated[str, Path(pattern=r"^[a-z_]+\.[a-z0-9_]+$", max_length=80)]


@router.get(
    "/versions",
    operation_id="admin_app_configs_list_versions",
    response_model=AdminAppVersionPageResponse,
    summary="Latest and minimum app versions per platform.",
)
async def admin_app_configs_list_versions(
    _staff: ConfigReaderDep,
    request: VersionListParams,
    use_case: ListVersionsUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAppVersionPageResponse:
    """Sort keys: `platform` (default). Roles: super_admin, admin, moderator, support
    (read-only)."""
    return AdminAppVersionPageResponse.from_dto(await use_case.execute(request))


@router.put(
    "/versions/{platform}",
    operation_id="admin_app_configs_update_version",
    response_model=AdminAppVersion,
    summary="Set the latest and minimum version of a platform.",
)
async def admin_app_configs_update_version(
    platform: Annotated[ClientPlatform, Path()],
    body: AdminAppVersionUpdateRequest,
    staff: ConfigWriterDep,
    use_case: UpdateVersionUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAppVersion:
    """`minimum_version` <= `latest_version` (semver). Raising the minimum makes the update
    mandatory for older installs (BRQ-01 S9.3, R15). Roles: super_admin, admin."""
    record = await use_case.execute(staff, platform.value, body.to_command())
    return AdminAppVersion.from_record(record)


@router.get(
    "/map",
    operation_id="admin_app_configs_get_map_config",
    response_model=AdminAppMapConfig,
    summary="The OSM map configuration.",
)
async def admin_app_configs_get_map_config(
    _staff: ConfigReaderDep,
    use_case: GetMapConfigUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAppMapConfig:
    """Roles: super_admin, admin, moderator, support (read-only)."""
    return AdminAppMapConfig.from_record(await use_case.execute())


@router.put(
    "/map",
    operation_id="admin_app_configs_update_map_config",
    response_model=AdminAppMapConfig,
    summary="Change the tile provider, attribution, zoom or default centre.",
)
async def admin_app_configs_update_map_config(
    body: AdminAppMapConfigUpdateRequest,
    staff: ConfigWriterDep,
    use_case: UpdateMapConfigUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAppMapConfig:
    """The tile URL template must contain `{z}`, `{x}`, `{y}` and no user identifier
    placeholder; the attribution must contain «© OpenStreetMap contributors» (BRQ-14 S3.4, R7,
    AC7, AC8). `max_zoom` must not be below `min_zoom` (VALIDATION_FAILED on `max_zoom`). Roles:
    super_admin, admin."""
    record = await use_case.execute(staff, body.to_command())
    return AdminAppMapConfig.from_record(record)


@router.get(
    "/parameters",
    operation_id="admin_app_configs_list_parameters",
    response_model=AdminAppParameterPageResponse,
    summary="Tunable server parameters.",
)
async def admin_app_configs_list_parameters(
    _staff: ConfigReaderDep,
    request: ParameterListParams,
    use_case: ListParametersUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAppParameterPageResponse:
    """Keys are seeded by module migrations; staff change values only. Sort keys: `key`
    (default). Roles: super_admin, admin, moderator, support (read-only)."""
    return AdminAppParameterPageResponse.from_dto(await use_case.execute(request))


@router.put(
    "/parameters/{key}",
    operation_id="admin_app_configs_update_parameter",
    response_model=AdminAppParameter,
    summary="Change the value of a parameter.",
)
async def admin_app_configs_update_parameter(
    key: ParameterKey,
    body: AdminAppParameterUpdateRequest,
    staff: ConfigWriterDep,
    use_case: UpdateParameterUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAppParameter:
    """For example ending the pilot pre-publication review with
    `events.pilot_pre_review_enabled = false` (BRQ-04 A14). R3 cases always stay in review.
    Roles: super_admin, admin."""
    record = await use_case.execute(staff, key, body.to_command())
    return AdminAppParameter.from_record(record)


@router.get(
    "/working-calendar",
    operation_id="admin_app_configs_list_calendar_days",
    response_model=AdminAppCalendarDayPageResponse,
    summary="Working-day overrides of the official Kazakhstan calendar.",
)
async def admin_app_configs_list_calendar_days(
    _staff: ConfigReaderDep,
    request: CalendarDayListParams,
    use_case: ListCalendarDaysUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
) -> AdminAppCalendarDayPageResponse:
    """Rows override the Monday–Friday default (holidays, transferred working days). Sort keys:
    `day` (default). Roles: super_admin, admin, moderator, support (read-only)."""
    day_filter = CalendarDayFilter(first=from_, last=to)
    return AdminAppCalendarDayPageResponse.from_dto(await use_case.execute(day_filter, request))


@router.put(
    "/working-calendar/{day}",
    operation_id="admin_app_configs_update_calendar_day",
    response_model=AdminAppCalendarDay,
    summary="Mark a day as working or non-working.",
)
async def admin_app_configs_update_calendar_day(
    day: Annotated[date, Path()],
    body: AdminAppCalendarDayUpdateRequest,
    staff: ConfigWriterDep,
    use_case: UpdateCalendarDayUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAppCalendarDay:
    """Applies to deadlines computed after the change; deadlines already stored on cases,
    deletions and incidents are not recomputed (Decision D-29). Roles: super_admin, admin."""
    record = await use_case.execute(staff, day, body.to_command())
    return AdminAppCalendarDay.from_record(record)


@router.get(
    "/maintenance",
    operation_id="admin_app_configs_get_maintenance",
    response_model=AdminAppMaintenance,
    summary="The planned maintenance window.",
)
async def admin_app_configs_get_maintenance(
    _staff: ConfigReaderDep,
    use_case: GetMaintenanceUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAppMaintenance:
    """Both times are null when no window is set (CA-1). Roles: super_admin, admin, moderator,
    support (read-only)."""
    return AdminAppMaintenance.from_record(await use_case.execute())


@router.put(
    "/maintenance",
    operation_id="admin_app_configs_update_maintenance",
    response_model=AdminAppMaintenance,
    summary="Set or clear the planned maintenance window.",
)
async def admin_app_configs_update_maintenance(
    body: AdminAppMaintenanceUpdateRequest,
    staff: ConfigWriterDep,
    use_case: UpdateMaintenanceUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAppMaintenance:
    """`starts_at` < `ends_at`, `ends_at` in the future and a window of at most 7 days; both
    null clears the window. Clients see the change within the 5-minute cache (CA-1). Roles:
    super_admin, admin."""
    record = await use_case.execute(staff, body.to_command())
    return AdminAppMaintenance.from_record(record)
