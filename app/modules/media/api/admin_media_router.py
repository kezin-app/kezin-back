from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, status

from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.core.authentication import require_staff_roles
from app.modules.media.api.dependencies import (
    AdminCompleteUploadUseCaseDep,
    AdminCreateUploadUseCaseDep,
)
from app.modules.media.api.schemas import (
    AdminMediaObjectResponse,
    AdminMediaUploadRequest,
    AdminMediaUploadResponse,
)

router = APIRouter(prefix="/admin/media", tags=["admin_media"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
PlacePhotoUploaderDep = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR)),
]


@router.post(
    "/uploads",
    operation_id="admin_media_create_upload",
    response_model=AdminMediaUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Reserve a place photo and get a presigned upload URL.",
)
async def admin_media_create_upload(
    body: AdminMediaUploadRequest,
    staff: PlacePhotoUploaderDep,
    use_case: AdminCreateUploadUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminMediaUploadResponse:
    """Purpose `place_photo` only; JPEG / PNG / HEIC up to 10 MB (Decision D-24). The PUT is
    valid 15 minutes. Alt text in RU/KK/EN is given when the photo is attached to the place
    (`admin_places_update_place`). Roles: super_admin, admin, moderator.
    Errors: MEDIA_TOO_LARGE (422), MEDIA_UNSUPPORTED_FORMAT (422), DEPENDENCY_UNAVAILABLE (503),
    FORBIDDEN (403). Trace: BRQ-13 S6 step 1; BRQ-04 S7."""
    return AdminMediaUploadResponse.from_dto(await use_case.execute(staff, body.to_command()))


@router.post(
    "/{media_id}/complete",
    operation_id="admin_media_complete_upload",
    response_model=AdminMediaObjectResponse,
    summary="Finish a place photo upload.",
)
async def admin_media_complete_upload(
    media_id: Annotated[UUID, Path()],
    staff: PlacePhotoUploaderDep,
    use_case: AdminCompleteUploadUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminMediaObjectResponse:
    """Same checks and processing as the app (size, magic bytes, decodable image, metadata
    stripped). Idempotent for a ready object. Roles: super_admin, admin, moderator (the
    uploader). Errors: MEDIA_NOT_FOUND (404), MEDIA_UPLOAD_MISSING (409), MEDIA_TOO_LARGE,
    MEDIA_UNSUPPORTED_FORMAT, MEDIA_UNREADABLE (422), DEPENDENCY_UNAVAILABLE (503),
    FORBIDDEN (403). Trace: BRQ-13 S6 step 1."""
    return AdminMediaObjectResponse.from_dto(await use_case.execute(staff, media_id))
