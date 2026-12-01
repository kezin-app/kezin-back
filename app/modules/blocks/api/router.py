from typing import Annotated, Literal

from fastapi import APIRouter, Header, Response, status

from app.core.authentication import CurrentUserIdDep
from app.modules.blocks.api.dependencies import CreateBlockUseCaseDep
from app.modules.blocks.api.schemas import BlockCreateRequest, BlockResponse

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
