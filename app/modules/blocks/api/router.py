from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Path, Response, status

from app.common.pagination.schemas import PaginationDep
from app.core.authentication import CurrentUserIdDep
from app.modules.blocks.api.dependencies import (
    CreateBlockUseCaseDep,
    DeleteBlockUseCaseDep,
    ListBlocksUseCaseDep,
)
from app.modules.blocks.api.schemas import (
    BlockCreateRequest,
    BlockEntryPageResponse,
    BlockResponse,
)

router = APIRouter(prefix="/blocks", tags=["blocks"])

# Contract headers of the blocks operations; `Accept-Language` is read by the locale middleware.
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


@router.post(
    "",
    operation_id="blocks_create_block",
    response_model=BlockResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_200_OK: {
            "model": BlockResponse,
            "description": "The user was already blocked; the existing block is returned.",
        }
    },
    summary="Block a user",
)
async def blocks_create_block(
    body: BlockCreateRequest,
    response: Response,
    user_id: CurrentUserIdDep,
    use_case: CreateBlockUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> BlockResponse:
    """The block applies at once and nobody is notified. Blocking an already blocked user returns
    the existing block (200). Staff accounts cannot be blocked. Needs the network; never queued
    offline. Errors: BLOCK_TARGET_NOT_FOUND (404), CANNOT_BLOCK_SELF (422),
    BLOCK_TARGET_NOT_ALLOWED (403). Trace: BRQ-11 S3, R6, A4, A9, AC7; BRQ-09 S3, R4."""
    created = await use_case.execute(user_id, body.user_id)
    if not created.created:
        response.status_code = status.HTTP_200_OK
    return BlockResponse.from_dto(created.entry)


@router.get(
    "",
    operation_id="blocks_list_blocks",
    response_model=BlockEntryPageResponse,
    summary="List the users the caller has blocked",
)
async def blocks_list_blocks(
    user_id: CurrentUserIdDep,
    use_case: ListBlocksUseCaseDep,
    request: PaginationDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> BlockEntryPageResponse:
    """Settings → Blocked users: the caller's own blocks, newest first. Blocks of the caller by
    others are never listed or revealed. Sort key: `created_at` (default). Errors:
    INVALID_SORT_KEY (422). Trace: BRQ-11 S3 step 2; BRQ-09 R4."""
    return BlockEntryPageResponse.from_dto(await use_case.execute(user_id, request))


@router.delete(
    "/{blocked_user_id}",
    operation_id="blocks_delete_block",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Unblock a user",
)
async def blocks_delete_block(
    blocked_user_id: Annotated[UUID, Path(description="User id of the blocked person.")],
    user_id: CurrentUserIdDep,
    use_case: DeleteBlockUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> Response:
    """ "Unblock" in Settings → Blocked users, and the 5-second "Undo" after blocking. The block
    row is deleted; the other user is not notified. Removals from events made by the block are not
    undone. Errors: BLOCK_NOT_FOUND (404). Trace: BRQ-11 S3 step 2, R6; BRQ-09 S3 step 2, R4."""
    await use_case.execute(user_id, blocked_user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
