from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response
from pydantic import BeforeValidator, StringConstraints

from app.core.security import guest_rate_limit
from app.modules.app_configs.api.dependencies import GetConfigUseCaseDep
from app.modules.app_configs.api.schemas import AppConfigResponse, ClientPlatform

router = APIRouter(prefix="/app-config", tags=["app_configs"])

CACHE_CONTROL = "public, max-age=300"  # Decision D-29, D-E5-7
VARY = "Accept-Language, X-Client-Platform, X-App-Version"


def _blank_is_missing(value: object) -> object:
    return None if isinstance(value, str) and not value.strip() else value


# Contract headers of `app_configs_get_config`; `Accept-Language` is read by the locale
# middleware and `X-Client-Instance` only keys the guest rate limit.
ClientPlatformHeader = Annotated[
    ClientPlatform | None,
    Header(
        alias="X-Client-Platform",
        description="Client platform, used for the version gate and per-platform config.",
    ),
]
AppVersionHeader = Annotated[
    str | None,
    Header(
        alias="X-App-Version",
        pattern=r"^\d+\.\d+\.\d+$",
        description="Installed app version (semver). Trace BRQ-01 S9, R15.",
    ),
]
ClientInstanceHeader = Annotated[
    Annotated[str, StringConstraints(min_length=16, max_length=64)] | None,
    BeforeValidator(_blank_is_missing),
    Header(
        alias="X-Client-Instance",
        description=(
            "Random value generated per app install, used only as a rate-limit key for guests."
        ),
    ),
]
AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]


@router.get(
    "",
    operation_id="app_configs_get_config",
    response_model=AppConfigResponse,
    summary="Version gate, map tiles and client limits.",
    dependencies=[Depends(guest_rate_limit())],
)
async def app_configs_get_config(
    response: Response,
    use_case: GetConfigUseCaseDep,
    client_platform: ClientPlatformHeader = None,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> AppConfigResponse:
    """Guest-callable (`security: []`). The server never refuses an old client."""
    result = await use_case.execute(
        None if client_platform is None else client_platform.value, app_version
    )
    response.headers["Cache-Control"] = CACHE_CONTROL
    response.headers["Vary"] = VARY
    return AppConfigResponse.from_dto(result)
