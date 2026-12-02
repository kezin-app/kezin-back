from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Path, status

from app.common.localization.service import translate
from app.common.responses.success_response import SuccessResponse
from app.core.authentication import CurrentUserIdDep
from app.modules.media.api.dependencies import (
    CompleteUploadUseCaseDep,
    CreateUploadUseCaseDep,
    DeleteMediaUseCaseDep,
    GetMediaUseCaseDep,
    UpdateAltDescriptionUseCaseDep,
)
from app.modules.media.api.schemas import (
    MediaAltTextRequest,
    MediaObjectResponse,
    MediaUploadRequest,
    MediaUploadResponse,
)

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


@router.post(
    "/uploads",
    operation_id="media_create_upload",
    response_model=MediaUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Reserve a media object and get a presigned upload URL.",
)
async def media_create_upload(
    body: MediaUploadRequest,
    user_id: CurrentUserIdDep,
    use_case: CreateUploadUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> MediaUploadResponse:
    """Checks purpose, format and declared size before any byte is sent: JPEG / PNG / HEIC up to
    10 MB (5 MB for report evidence). The presigned PUT is valid 15 minutes and bound to the
    content type and length. `place_photo` is staff-only. Errors: MEDIA_PURPOSE_NOT_ALLOWED (403),
    MEDIA_TOO_LARGE (422), MEDIA_UNSUPPORTED_FORMAT (422), DEPENDENCY_UNAVAILABLE (503).
    Trace: BRQ-02 S9.2-S9.3, R12, R14, A14, A19, AC16; BRQ-04 R7; BRQ-11 S1.2, 4.7."""
    return MediaUploadResponse.from_dto(await use_case.execute(user_id, body.to_command()))


@router.post(
    "/{media_id}/complete",
    operation_id="media_complete_upload",
    response_model=MediaObjectResponse,
    summary="Finish an upload; the server checks and processes the file.",
)
async def media_complete_upload(
    media_id: Annotated[UUID, Path()],
    user_id: CurrentUserIdDep,
    use_case: CompleteUploadUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> MediaObjectResponse:
    """Called after the PUT succeeds. The server checks the stored object (real size, magic bytes,
    decodable image), strips metadata (GPS included), converts HEIC to JPEG, records width and
    height and marks the object `ready`. A file that fails the checks is `rejected` and deleted;
    nothing is attached, so the previous photo stays. Idempotent for a ready object.
    Errors: MEDIA_NOT_FOUND (404), MEDIA_UPLOAD_MISSING (409), MEDIA_TOO_LARGE,
    MEDIA_UNSUPPORTED_FORMAT, MEDIA_UNREADABLE (422), DEPENDENCY_UNAVAILABLE (503).
    Trace: BRQ-02 S9.3, A14, A19, R12, AC16; BRQ-04 R7; BRQ-11 4.7; BRQ-14 R8."""
    return MediaObjectResponse.from_dto(await use_case.execute(media_id=media_id, user_id=user_id))


@router.patch(
    "/{media_id}",
    operation_id="media_update_alt_text",
    response_model=MediaObjectResponse,
    summary='Set or clear the alt text ("Photo description").',
)
async def media_update_alt_text(
    media_id: Annotated[UUID, Path()],
    body: MediaAltTextRequest,
    user_id: CurrentUserIdDep,
    use_case: UpdateAltDescriptionUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> MediaObjectResponse:
    """Up to 120 characters, trimmed; empty or null clears it. Optional for avatar and cover;
    event photos need it before publishing, which events checks. Errors: MEDIA_NOT_FOUND (404).
    Trace: BRQ-02 S9.4, R12, AC12; BRQ-04 R7."""
    return MediaObjectResponse.from_dto(
        await use_case.execute(media_id=media_id, user_id=user_id, alt_text=body.alt_text)
    )


@router.delete(
    "/{media_id}",
    operation_id="media_delete_media",
    response_model=SuccessResponse,
    summary="Discard an own media object that is not in use.",
)
async def media_delete_media(
    media_id: Annotated[UUID, Path()],
    user_id: CurrentUserIdDep,
    use_case: DeleteMediaUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> SuccessResponse:
    """For an upload the user abandoned. An attached image is removed through its owner's
    operation instead (e.g. users_remove_cover). Errors: MEDIA_NOT_FOUND (404), MEDIA_IN_USE (409).
    Trace: BRQ-02 S9, A14."""
    await use_case.execute(media_id=media_id, user_id=user_id)
    return SuccessResponse(message=translate("media_discarded"))
