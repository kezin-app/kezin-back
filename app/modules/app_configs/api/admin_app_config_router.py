from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.core.authentication import require_staff_roles
from app.modules.app_configs.api.dependencies import (
    GetMapConfigUseCaseDep,
    ListVersionsUseCaseDep,
    UpdateMapConfigUseCaseDep,
    UpdateVersionUseCaseDep,
)
from app.modules.app_configs.api.schemas import (
    AdminAppMapConfig,
    AdminAppMapConfigUpdateRequest,
    AdminAppVersion,
    AdminAppVersionPageResponse,
    AdminAppVersionUpdateRequest,
    ClientPlatform,
)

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
    AC7, AC8). Roles: super_admin, admin."""
    record = await use_case.execute(staff, body.to_command())
    return AdminAppMapConfig.from_record(record)
