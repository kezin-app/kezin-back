import asyncio
import contextlib
import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Final, Literal
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    Header,
    Path,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from pydantic import BaseModel, TypeAdapter, ValidationError
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from app.common.clock import utc_now
from app.common.exceptions.base import ApplicationError, DependencyUnavailableError
from app.common.idempotency.dependency import IDEMPOTENCY_KEY_HEADER, IdempotentRequest
from app.common.idempotency.entities import StoredResponse
from app.common.idempotency.openapi import IDEMPOTENCY_RESPONSES
from app.common.idempotency.responses import stored_http_response
from app.common.localization.locale_resolver import locale_from_request
from app.common.localization.service import reset_locale, set_locale
from app.common.pagination.schemas import PaginationDep
from app.common.responses.error_response import ErrorDetails, ErrorPresentation
from app.core.authentication import CurrentUserIdDep
from app.core.idempotency import idempotent
from app.modules.chats.api.dependencies import (
    SEND_MESSAGE_SCOPE,
    ChatSocketDeps,
    ChatSocketDepsDep,
    GetChatByEventUseCaseDep,
    GetChatUseCaseDep,
    ListChatMessagesUseCaseDep,
    SendMessageUseCaseDep,
    UpdateReadMarkerUseCaseDep,
    claim_socket_send,
    release_socket_send,
)
from app.modules.chats.api.schemas import (
    ChatMessagePageResponse,
    ChatReadMarkerResponse,
    ChatReadMarkerUpdateRequest,
    ChatResponse,
    ChatSendMessageRequest,
    ChatSendMessageResponse,
    ChatSocketClientFrame,
    ChatSocketErrorFrame,
    ChatSocketMarkReadFrame,
    ChatSocketMessageAckFrame,
    ChatSocketPingFrame,
    ChatSocketPongFrame,
    ChatSocketReadMarkerUpdatedFrame,
    ChatSocketReadyFrame,
    ChatSocketSendMessageFrame,
    ChatSocketSubscribedFrame,
    ChatSocketSubscribeFrame,
    ChatSocketUnsubscribeFrame,
    ChatUserMessage,
)
from app.modules.chats.application.dto import (
    OpenedSocketDto,
    SendMessageCommand,
    UpdateReadMarkerCommand,
)
from app.modules.chats.domain.exceptions import ChatSocketRefusedError
from app.modules.chats.domain.rules.socket_frames import FrameRoute, frame_target
from app.modules.chats.domain.rules.socket_session import (
    CLOSE_IDLE,
    CLOSE_SERVER_ERROR,
    CLOSE_TRY_AGAIN_LATER,
    CLOSE_UNAUTHORIZED,
)

logger = logging.getLogger(__name__)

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
    operation_id=SEND_MESSAGE_SCOPE,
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
    idempotency: Annotated[IdempotentRequest, Depends(idempotent(SEND_MESSAGE_SCOPE))],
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


@router.put(
    "/{chat_id}/read-marker",
    operation_id="chats_update_read_marker",
    response_model=ChatReadMarkerResponse,
    summary="Move the read marker",
)
async def chats_update_read_marker(
    chat_id: Annotated[UUID, Path()],
    body: ChatReadMarkerUpdateRequest,
    user_id: CurrentUserIdDep,
    use_case: UpdateReadMarkerUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ChatReadMarkerResponse:
    """Moves the caller's read marker to the given message (sent when the chat is opened and while
    new messages are shown). The marker only moves forward; an older message id leaves it
    unchanged. Unread = later messages of other authors with status sent, excluding authors the
    caller blocked; own messages and system messages are never unread. Returns the new unread
    count of this chat; the My events item and tab badge read the same value through plans.
    Allowed in states open and read_only. Errors: CHAT_NOT_FOUND (404), CHAT_MEMBERS_ONLY (403),
    CHAT_MESSAGE_NOT_FOUND (404). Trace: BRQ-09 S1, R4, R8, AC11, AC12; BRQ-08 R7, AC12."""
    command = UpdateReadMarkerCommand(
        chat_id=chat_id, last_read_message_id=body.last_read_message_id
    )
    return ChatReadMarkerResponse.from_dto(await use_case.execute(user_id, command))


def _as_utc(value: datetime | None) -> datetime | None:
    """A history cursor without a time zone is read as UTC (Decision D-CHT-17)."""
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=UTC)


@router.get(
    "/{chat_id}/messages",
    operation_id="chats_list_messages",
    response_model=ChatMessagePageResponse,
    summary="List chat history",
)
async def chats_list_messages(
    chat_id: Annotated[UUID, Path()],
    user_id: CurrentUserIdDep,
    use_case: ListChatMessagesUseCaseDep,
    request: PaginationDep,
    before_created_at: Annotated[
        datetime | None,
        Query(description="Only messages created strictly before this instant (older page)."),
    ] = None,
    after_created_at: Annotated[
        datetime | None,
        Query(
            description="Only messages created strictly after this instant (catch-up after "
            "reconnect)."
        ),
    ] = None,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ChatMessagePageResponse:
    """History of the chat for a member. The client opens the chat with limit=50,
    sorting_method=desc and loads older pages with before_created_at = created_at of the oldest
    loaded message; after reconnecting it fetches missed messages with after_created_at and
    sorting_method=asc. Messages of users the caller has blocked are omitted for the caller;
    messages hidden at triage are omitted for every member, the author included (Q-CHATS-4);
    messages removed by a moderator are returned as ChatRemovedMessage without text. Messages of
    left or removed participants stay. Readable in states open and read_only. Sort keys:
    created_at (only). Errors: CHAT_NOT_FOUND (404), CHAT_MEMBERS_ONLY (403), INVALID_SORT_KEY
    (422). Trace: BRQ-09 S1, S3, A2, A11, R3, R4, AC4, AC5, AC7, AC10; BRQ-11 R6."""
    return ChatMessagePageResponse.from_dto(
        await use_case.execute(
            user_id,
            chat_id,
            request,
            before=_as_utc(before_created_at),
            after=_as_utc(after_created_at),
        )
    )


# ---------- /v1/chats/ws (chats_connect_socket; story 19-8) ----------

_CLIENT_FRAME: Final = TypeAdapter(ChatSocketClientFrame)
_FRAME_TYPES: Final = frozenset({"subscribe", "unsubscribe", "send_message", "mark_read", "ping"})
_OUTBOX_LIMIT: Final = 256
_CLOSE_DRAIN_SECONDS: Final = 5.0
_BEARER_PREFIX: Final = "bearer "
_FIELD_MESSAGE_KEYS: Final = {
    "missing": "field_required",
    "string_too_short": "string_too_short",
    "string_too_long": "string_too_long",
    "string_type": "invalid_string",
    "uuid_parsing": "invalid_uuid",
    "uuid_type": "invalid_uuid",
}


@dataclass(frozen=True)
class _Close:
    code: int


def _bearer_token(websocket: WebSocket) -> str | None:
    """The access token of the handshake's `Authorization: Bearer` header; never logged."""
    authorization = websocket.headers.get("authorization", "")
    if not authorization.lower().startswith(_BEARER_PREFIX):
        return None
    return authorization[len(_BEARER_PREFIX) :].strip() or None


def _frame_json(frame: BaseModel) -> dict[str, Any]:
    return frame.model_dump(mode="json")


def _raw_request_id(raw: Any) -> UUID | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("request_id"), str):
        return None
    try:
        return UUID(raw["request_id"])
    except ValueError:
        return None


def _field_name(location: tuple[int | str, ...]) -> str:
    """The field of a frame error without the discriminator tag pydantic puts first."""
    parts = location[1:] if location and location[0] in _FRAME_TYPES else location
    return ".".join(str(part) for part in parts) or "request"


class _ChatSocket:
    """One accepted socket (chats.yaml `chats_connect_socket`; Decision D-CHT-42, D-CHT-43).

    The reader handles client frames one at a time, each through its use case on a session of
    its own; the writer is the only task that sends, so published frames, answers and the close
    keep their order. The hub hands over published frames without waiting: chat frames reach the
    socket only for its subscribed chats, `unread_changed` always, and an answer frame only for a
    request of this socket; an internal `socket_close` closes it with its code (D-CHT-55). More
    than 256 frames waiting closes the socket with 1013, so a slow
    client reconnects and catches up from history. No token and no message text is logged.
    """

    def __init__(self, websocket: WebSocket, deps: ChatSocketDeps, token: str | None) -> None:
        self._websocket = websocket
        self._deps = deps
        self._token = token
        self.connection_id = uuid4()
        self._user_id: UUID | None = None
        self._subscribed: set[UUID] = set()
        self._awaiting: set[UUID] = set()
        self._outbox: asyncio.Queue[dict[str, Any] | _Close] = asyncio.Queue()
        self._closing = False
        self._cleanup: asyncio.Task[None] | None = None

    # ---- ChatSocketListener ----

    def deliver(self, frame: Mapping[str, Any]) -> None:
        target = frame_target(frame)
        if target.route is FrameRoute.CLOSE and target.close_code is not None:
            self.close(target.close_code)
            return
        if target.route is FrameRoute.CHAT:
            if target.key not in self._subscribed:
                return
            if target.ends_subscription and target.key is not None:
                self._subscribed.discard(target.key)
        elif target.route is FrameRoute.ANSWER:
            if target.key not in self._awaiting:
                return
            self._awaiting.discard(target.key)
        elif target.route is FrameRoute.DROP:
            return
        self._send(dict(frame))

    def close(self, code: int) -> None:
        if self._closing:
            return
        self._closing = True
        self._outbox.put_nowait(_Close(code))

    # ---- lifecycle ----

    async def serve(self) -> None:
        await self._websocket.accept()
        try:
            opened = await self._open()
        except ChatSocketRefusedError as refused:
            await self._close_now(refused.close_code)
            return
        except Exception:
            logger.exception("chat_socket_open_failed")
            await self._close_now(CLOSE_SERVER_ERROR)
            return
        self._user_id = opened.user_id
        # `ready` is queued first, so a frame the hub hands over meanwhile follows it.
        self._send(_frame_json(ChatSocketReadyFrame(user_id=opened.user_id, server_time=utc_now())))
        try:
            await self._deps.hub.attach(opened.user_id, self)
            await self._run(opened.expires_at)
        except DependencyUnavailableError:
            logger.warning("chat_socket_hub_unavailable dependency=redis")
            await self._close_now(CLOSE_SERVER_ERROR)
        finally:
            self._deps.hub.detach(opened.user_id, self)
            # The cleanup runs as its own task: a cancelled connection (client gone, shutdown)
            # still frees its registry place, and the cancellation itself is not swallowed.
            self._cleanup = asyncio.create_task(
                self._deps.close_socket().execute(
                    opened.user_id, self.connection_id, tuple(self._subscribed)
                )
            )
            await asyncio.shield(self._cleanup)

    async def _close_now(self, code: int) -> None:
        with contextlib.suppress(WebSocketDisconnect, RuntimeError, OSError):
            await self._websocket.close(code)

    async def _open(self) -> OpenedSocketDto:
        async with self._deps.session() as session:
            return await self._deps.open_socket(session).execute(self._token, self.connection_id)

    async def _run(self, token_expires_at: datetime) -> None:
        reader = asyncio.create_task(self._read(token_expires_at))
        writer = asyncio.create_task(self._write())
        done, _ = await asyncio.wait({reader, writer}, return_when=asyncio.FIRST_COMPLETED)
        if reader in done and self._closing:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(asyncio.shield(writer), _CLOSE_DRAIN_SECONDS)
        for task in (reader, writer):
            task.cancel()
        await asyncio.gather(reader, writer, return_exceptions=True)

    async def _write(self) -> None:
        while True:
            item = await self._outbox.get()
            try:
                if isinstance(item, _Close):
                    await self._websocket.close(item.code)
                    return
                await self._websocket.send_text(json.dumps(item, ensure_ascii=False))
            except WebSocketDisconnect, RuntimeError, OSError:
                return

    def _send(self, frame: dict[str, Any]) -> None:
        if self._closing:
            return
        if self._outbox.qsize() >= _OUTBOX_LIMIT:
            logger.warning(
                "chat_socket_backlog_full user_id=%s connection_id=%s",
                self._user_id,
                self.connection_id,
            )
            while not self._outbox.empty():
                self._outbox.get_nowait()
            self.close(CLOSE_TRY_AGAIN_LATER)
            return
        self._outbox.put_nowait(frame)

    async def _read(self, token_expires_at: datetime) -> None:
        idle = self._deps.limits.idle_close.total_seconds()
        while not self._closing:
            token_left = (token_expires_at - utc_now()).total_seconds()
            try:
                async with asyncio.timeout(max(min(idle, token_left), 0)):
                    message = await self._websocket.receive()
            except TimeoutError:
                self.close(CLOSE_UNAUTHORIZED if token_left <= idle else CLOSE_IDLE)
                return
            if message["type"] == "websocket.disconnect":
                return
            await self._handle(message.get("text"))

    # ---- frames ----

    async def _handle(self, text: str | None) -> None:
        raw: Any = None
        try:
            raw = json.loads(text) if text is not None else None
            frame = _CLIENT_FRAME.validate_python(raw)
        except (ValueError, RecursionError, ValidationError) as error:
            self._send_validation_error(_raw_request_id(raw), error)
            return
        request_id = getattr(frame, "request_id", None)
        try:
            await self._refresh()
            await self._dispatch(frame)
        except ChatSocketRefusedError as refused:
            self.close(refused.close_code)
        except ApplicationError as error:
            self._forget(request_id)
            self._log_frame_error(frame.type, error)
            self._send_error(request_id, self._deps.error_body(error))
        except RedisError, SQLAlchemyError, OSError:
            self._forget(request_id)
            logger.error(
                "chat_socket_dependency_failed frame=%s user_id=%s",
                frame.type,
                self._user_id,
                exc_info=True,
            )
            self._send_error(
                request_id,
                self._deps.code_body(
                    "DEPENDENCY_UNAVAILABLE", presentation=ErrorPresentation.ALERT
                ),
            )
        except Exception:
            self._forget(request_id)
            logger.exception(
                "chat_socket_frame_failed frame=%s user_id=%s", frame.type, self._user_id
            )
            self._send_error(request_id, self._deps.internal_error_body())

    def _forget(self, request_id: UUID | None) -> None:
        if request_id is not None:
            self._awaiting.discard(request_id)

    async def _refresh(self) -> None:
        assert self._user_id is not None
        async with self._deps.session() as session:
            await self._deps.refresh_socket(session).execute(
                self._token, self._user_id, self.connection_id, tuple(self._subscribed)
            )

    async def _dispatch(self, frame: Any) -> None:
        match frame:
            case ChatSocketPingFrame():
                self._send(_frame_json(ChatSocketPongFrame(server_time=utc_now())))
            case ChatSocketSubscribeFrame():
                await self._subscribe(frame)
            case ChatSocketUnsubscribeFrame():
                await self._unsubscribe(frame)
            case ChatSocketSendMessageFrame():
                await self._send_message(frame)
            case ChatSocketMarkReadFrame():
                await self._mark_read(frame)

    async def _subscribe(self, frame: ChatSocketSubscribeFrame) -> None:
        assert self._user_id is not None
        # Subscribed before the view is read, so a frame published meanwhile is not dropped.
        was_subscribed = frame.chat_id in self._subscribed
        self._subscribed.add(frame.chat_id)
        try:
            async with self._deps.session() as session:
                view = await self._deps.subscribe_chat(session).execute(
                    self._user_id, frame.chat_id, self.connection_id
                )
        except BaseException:
            if not was_subscribed:
                self._subscribed.discard(frame.chat_id)
            raise
        self._send(
            _frame_json(
                ChatSocketSubscribedFrame(
                    request_id=frame.request_id, chat=ChatResponse.from_dto(view)
                )
            )
        )

    async def _unsubscribe(self, frame: ChatSocketUnsubscribeFrame) -> None:
        assert self._user_id is not None
        self._subscribed.discard(frame.chat_id)
        await self._deps.unsubscribe_chat().execute(
            self._user_id, frame.chat_id, self.connection_id
        )

    async def _send_message(self, frame: ChatSocketSendMessageFrame) -> None:
        assert self._user_id is not None
        async with self._deps.session() as session:
            claim = await claim_socket_send(
                session, self._user_id, frame.chat_id, frame.client_message_id, frame.text
            )
            try:
                if claim.replay is not None:
                    body = claim.replay.body
                else:
                    assert claim.completion is not None
                    body = await self._deps.send_message(session).execute(
                        self._user_id,
                        SendMessageCommand(
                            chat_id=frame.chat_id,
                            client_message_id=frame.client_message_id,
                            text=frame.text,
                        ),
                        claim.completion,
                    )
            finally:
                await release_socket_send(claim)
        ack = ChatSocketMessageAckFrame(
            request_id=frame.request_id,
            client_message_id=frame.client_message_id,
            message=ChatUserMessage.model_validate(body["message"]),
        )
        # The stored message is sent as stored, byte for byte the REST answer and its replays.
        self._send({**_frame_json(ack), "message": body["message"]})

    async def _mark_read(self, frame: ChatSocketMarkReadFrame) -> None:
        assert self._user_id is not None
        self._awaiting.add(frame.request_id)
        async with self._deps.session() as session:
            marker = await self._deps.update_read_marker(session).execute(
                self._user_id,
                UpdateReadMarkerCommand(
                    chat_id=frame.chat_id,
                    last_read_message_id=frame.last_read_message_id,
                    request_id=frame.request_id,
                ),
            )
        if frame.request_id not in self._awaiting:
            return
        self._awaiting.discard(frame.request_id)
        self._send(
            _frame_json(
                ChatSocketReadMarkerUpdatedFrame(
                    request_id=frame.request_id, marker=ChatReadMarkerResponse.from_dto(marker)
                )
            )
        )

    # ---- errors ----

    def _send_error(self, request_id: UUID | None, body: Mapping[str, Any]) -> None:
        frame = ChatSocketErrorFrame(
            request_id=request_id,
            message=body["message"],
            details=ErrorDetails.model_validate(body["details"]),
        )
        self._send(_frame_json(frame))

    def _send_validation_error(self, request_id: UUID | None, error: Exception) -> None:
        field_errors = [{"field_name": "request", "message": "invalid_value"}]
        if isinstance(error, ValidationError):
            field_errors = [
                {
                    "field_name": _field_name(item["loc"]),
                    "message": _FIELD_MESSAGE_KEYS.get(item["type"], "invalid_value"),
                }
                for item in error.errors()
            ]
        logger.info(
            "chat_socket_frame_invalid user_id=%s fields=%s",
            self._user_id,
            [item["field_name"] for item in field_errors],
        )
        self._send_error(
            request_id,
            self._deps.code_body(
                "VALIDATION_FAILED",
                presentation=ErrorPresentation.INLINE,
                context={"field_errors": field_errors},
            ),
        )

    def _log_frame_error(self, frame_type: str, error: ApplicationError) -> None:
        logger.log(
            error.log_level,
            "chat_socket_frame_error code=%s frame=%s user_id=%s context=%r",
            error.code,
            frame_type,
            self._user_id,
            error.log_context,
        )


@router.websocket("/ws", name="chats_connect_socket")
async def chats_connect_socket(websocket: WebSocket, deps: ChatSocketDepsDep) -> None:
    """`chats_connect_socket` (chats.yaml): the access token of the `Authorization` header is
    validated on connect (4401 invalid or expired, 4403 restricted or not active, 4429 more than
    5 sockets), then `ready`, the client frames and the published frames until the client leaves,
    90 s pass without a frame or the token expires (4401). Trace: BRQ-09 S1, A2, A3, A11, R1, R4,
    R8, AC1, AC4, AC7, AC10, AC12; BRQ-08 R7; AD-13."""
    handshake = Request({"type": "http", "headers": websocket.scope.get("headers", [])})
    locale = set_locale(locale_from_request(handshake))
    try:
        await _ChatSocket(websocket, deps, _bearer_token(websocket)).serve()
    finally:
        reset_locale(locale)
