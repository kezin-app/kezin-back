from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Request, Response, status

from app.common.idempotency.dependency import IDEMPOTENCY_KEY_HEADER, IdempotentRequest
from app.common.idempotency.entities import StoredResponse
from app.common.idempotency.openapi import IDEMPOTENCY_RESPONSES
from app.common.idempotency.responses import stored_http_response
from app.core.authentication import CurrentUserIdDep
from app.core.idempotency import idempotent
from app.modules.chats.api.dependencies import (
    GetChatByEventUseCaseDep,
    GetChatUseCaseDep,
    SendMessageUseCaseDep,
)
from app.modules.chats.api.schemas import (
    ChatResponse,
    ChatSendMessageRequest,
    ChatSendMessageResponse,
)
from app.modules.chats.application.dto import SendMessageCommand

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


@router.post(
    "/{chat_id}/messages",
    operation_id="chats_send_message",
    response_model=ChatSendMessageResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Send a message",
    responses={
        200: {
            "model": ChatSendMessageResponse,
            "description": "Replay of an already stored message (same Idempotency-Key and text).",
        },
        **IDEMPOTENCY_RESPONSES,
    },
)
async def chats_send_message(
    chat_id: Annotated[UUID, Path()],
    body: ChatSendMessageRequest,
    request: Request,
    user_id: CurrentUserIdDep,
    idempotency: Annotated[IdempotentRequest, Depends(idempotent("chats_send_message"))],
    use_case: SendMessageUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> Response:
    """REST path for sending (fallback when the WebSocket is down, and the retry path for messages
    kept as "not sent"). Text only, 1-2 000 characters after trimming. The message and the
    chats.message.sent outbox row commit together; the fan-out to online members runs after
    commit. A retry with the same Idempotency-Key and text returns the stored message with 200;
    the same key with another text is IDEMPOTENCY_KEY_REUSED. 10 messages per rolling minute per
    author; the 11th is refused and sending pauses for 1 minute (retry_at). Errors:
    CHAT_NOT_FOUND (404), CHAT_MEMBERS_ONLY (403), CHAT_READ_ONLY (409), IDEMPOTENCY_KEY_REUSED
    (409), IDEMPOTENCY_KEY_IN_PROGRESS (409), CHAT_MESSAGE_INVALID_LENGTH (422),
    CHAT_RATE_LIMITED (429). Trace: BRQ-09 S1, A3, A4, A5, A6, A7, R2, R3, R4, AC1, AC5, AC6,
    AC7."""
    # The common dependency validated the header as a UUID; it is the message's client id.
    command = SendMessageCommand(
        chat_id=chat_id,
        client_message_id=UUID(request.headers[IDEMPOTENCY_KEY_HEADER]),
        text=body.text,
    )
    sent = await use_case.execute(user_id, command, idempotency)
    return stored_http_response(StoredResponse(status_code=status.HTTP_201_CREATED, body=sent))
