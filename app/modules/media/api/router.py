from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Path

from app.core.authentication import CurrentUserIdDep
from app.modules.media.api.dependencies import GetMediaUseCaseDep
from app.modules.media.api.schemas import MediaObjectResponse

router = APIRouter(prefix="/media", tags=["media"])

# Contract headers of the media operations; `Accept-Language` is read by the locale middleware.
AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
ClientPlatformHeader = Annotated[
    Literal["ios", "android", "web"] | None,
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


@router.get(
    "/{media_id}",
    operation_id="media_get_media",
    response_model=MediaObjectResponse,
    summary="One of the user's own media objects.",
)
async def media_get_media(
    media_id: Annotated[UUID, Path()],
    user_id: CurrentUserIdDep,
    use_case: GetMediaUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> MediaObjectResponse:
    """Owner only; shows processing state and moderation visibility (a hidden photo is
    `hidden` for its owner while everyone sees the default, BRQ-02 A16).
    Errors: MEDIA_NOT_FOUND (404). Trace: BRQ-02 S9.3, A16; BRQ-11 A12."""
    return MediaObjectResponse.from_dto(await use_case.execute(media_id=media_id, user_id=user_id))
