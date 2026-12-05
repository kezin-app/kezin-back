from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Path

from app.core.authentication import CurrentUserIdDep
from app.modules.chats.api.dependencies import GetChatByEventUseCaseDep, GetChatUseCaseDep
from app.modules.chats.api.schemas import ChatResponse

router = APIRouter(prefix="/chats", tags=["chats"])

# Contract headers of the chats operations; `Accept-Language` is read by the locale middleware.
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
    "/events/{event_id}/chat",
    operation_id="chats_get_chat_by_event",
    response_model=ChatResponse,
    summary="Get the chat of an event",
)
async def chats_get_chat_by_event(
    event_id: Annotated[UUID, Path(description="Event whose chat is requested.")],
    user_id: CurrentUserIdDep,
    use_case: GetChatByEventUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ChatResponse:
    """Entry point from the event page and from the event's item in My events. Returns the chat of
    the event with its state, the caller's role, composer availability and unread count. The
    server checks membership on every call (Organizer or joined Participant); waitlisted,
    pending, left or removed users get CHAT_MEMBERS_ONLY, and a Private Event chat is returned
    only to members. Draft and under-review events have no chat (CHAT_NOT_FOUND). Errors:
    CHAT_NOT_FOUND (404), CHAT_MEMBERS_ONLY (403). Trace: BRQ-09 S1, A1, A2, A10, R1, R8, AC2,
    AC4, AC11."""
    return ChatResponse.from_dto(await use_case.execute(user_id, event_id))


@router.get(
    "/{chat_id}",
    operation_id="chats_get_chat",
    response_model=ChatResponse,
    summary="Get a chat",
)
async def chats_get_chat(
    chat_id: Annotated[UUID, Path()],
    user_id: CurrentUserIdDep,
    use_case: GetChatUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ChatResponse:
    """Same view as chats_get_chat_by_event, addressed by chat id (push N9 deep link). Membership
    is checked on every call. Errors: CHAT_NOT_FOUND (404), CHAT_MEMBERS_ONLY (403). Trace:
    BRQ-09 S1, A1, A2, A7, A10, R1, R3, AC2, AC4, AC5; BRQ-10 R1 (N9 opens Chat)."""
    return ChatResponse.from_dto(await use_case.execute(user_id, chat_id))
