import json
import logging
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from functools import cache
from typing import Annotated, Any, Final, cast
from uuid import UUID

import anyio
from fastapi import Depends, WebSocket
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.access_tokens import AccessTokenService
from app.common.contracts.accounts import AccountReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.common.events.registry import EventRegistry
from app.common.exceptions.base import ApplicationError
from app.common.exceptions.handlers import ErrorBoundary
from app.common.idempotency.completion import ClaimedIdempotencyCompletion
from app.common.idempotency.entities import (
    IdempotencyClaim,
    IdempotencyIdentity,
    StoredResponse,
)
from app.common.idempotency.hashing import compute_request_hash
from app.common.idempotency.store import IdempotencyStore
from app.common.responses.error_response import ErrorPresentation
from app.core.config import get_settings
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_access_state_store,
    get_access_token_service,
    get_access_token_signer,
    get_account_reader,
    get_auth_repository,
    get_block_reader,
    get_event_membership_reader,
    get_event_outbox,
    get_event_reader,
    get_media_reader,
    get_person_reader,
    get_place_catalog_reader,
    get_staff_activity_store,
)
from app.core.error_registry import build_error_registry
from app.core.outbox.store import OutboxStore
from app.core.redis import get_redis
from app.core.storage import ObjectStorage
from app.modules.chats.application.dto import SocketLimits
from app.modules.chats.application.use_cases.close_socket import CloseSocketUseCase
from app.modules.chats.application.use_cases.get_chat import GetChatUseCase
from app.modules.chats.application.use_cases.get_chat_by_event import GetChatByEventUseCase
from app.modules.chats.application.use_cases.list_chat_messages import ListChatMessagesUseCase
from app.modules.chats.application.use_cases.open_socket import OpenSocketUseCase
from app.modules.chats.application.use_cases.refresh_socket import RefreshSocketUseCase
from app.modules.chats.application.use_cases.send_message import (
    SendMessageUseCase,
    SendRateLimit,
)
from app.modules.chats.application.use_cases.subscribe_chat import SubscribeChatUseCase
from app.modules.chats.application.use_cases.unsubscribe_chat import UnsubscribeChatUseCase
from app.modules.chats.application.use_cases.update_read_marker import UpdateReadMarkerUseCase
from app.modules.chats.domain.interfaces.integrations import ChatSocketHub
from app.modules.chats.domain.interfaces.stores import ChatRealtimeStore, ChatSocketRegistryStore
from app.modules.chats.infrastructure.integrations.redis_chat_socket_hub import (
    RedisChatSocketHub,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_chat_message_repository import (
    SqlAlchemyChatMessageRepository,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyChatRepository,
)
from app.modules.chats.infrastructure.redis.redis_chat_realtime_store import (
    RedisChatRealtimeStore,
)

logger = logging.getLogger(__name__)

SEND_MESSAGE_SCOPE: Final = "chats_send_message"


def get_chat_by_event_use_case(
    session: AsyncSession = Depends(get_db),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
) -> GetChatByEventUseCase:
    return GetChatByEventUseCase(SqlAlchemyChatRepository(session), events, memberships, blocks)


GetChatByEventUseCaseDep = Annotated[GetChatByEventUseCase, Depends(get_chat_by_event_use_case)]


def get_chat_use_case(
    session: AsyncSession = Depends(get_db),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
) -> GetChatUseCase:
    return GetChatUseCase(SqlAlchemyChatRepository(session), events, memberships, blocks)


GetChatUseCaseDep = Annotated[GetChatUseCase, Depends(get_chat_use_case)]


def get_chat_realtime_store(redis: Redis = Depends(get_redis)) -> ChatRealtimeStore:
    return RedisChatRealtimeStore(redis)


def send_message_use_case(
    session: AsyncSession = Depends(get_db),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    people: PersonReader = Depends(get_person_reader),
    realtime: ChatRealtimeStore = Depends(get_chat_realtime_store),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> SendMessageUseCase:
    settings = get_settings()
    return SendMessageUseCase(
        SqlAlchemyChatRepository(session),
        memberships,
        blocks,
        people,
        realtime,
        outbox,
        SqlAlchemyUnitOfWork(session),
        SendRateLimit(
            limit=settings.chat_messages_per_minute,
            window=timedelta(minutes=1),
            pause=timedelta(seconds=settings.chat_rate_pause_seconds),
        ),
    )


SendMessageUseCaseDep = Annotated[SendMessageUseCase, Depends(send_message_use_case)]


def update_read_marker_use_case(
    session: AsyncSession = Depends(get_db),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    realtime: ChatRealtimeStore = Depends(get_chat_realtime_store),
    outbox: EventOutbox = Depends(get_event_outbox),
    accounts: AccountReader = Depends(get_account_reader),
) -> UpdateReadMarkerUseCase:
    return UpdateReadMarkerUseCase(
        SqlAlchemyChatRepository(session),
        SqlAlchemyChatMessageRepository(session),
        memberships,
        blocks,
        realtime,
        outbox,
        SqlAlchemyUnitOfWork(session),
        accounts,
    )


UpdateReadMarkerUseCaseDep = Annotated[
    UpdateReadMarkerUseCase, Depends(update_read_marker_use_case)
]


def get_list_chat_messages_use_case(
    session: AsyncSession = Depends(get_db),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    people: PersonReader = Depends(get_person_reader),
) -> ListChatMessagesUseCase:
    return ListChatMessagesUseCase(
        SqlAlchemyChatRepository(session),
        SqlAlchemyChatMessageRepository(session),
        memberships,
        blocks,
        people,
    )


ListChatMessagesUseCaseDep = Annotated[
    ListChatMessagesUseCase, Depends(get_list_chat_messages_use_case)
]


# ---------- /v1/chats/ws (story 19-8) ----------
# A socket outlives any request: each client frame runs its use case on a session of its own,
# built here from the application state, with the same ports the REST dependencies bind
# (Decision D-CHT-45).


def build_chat_socket_hub(redis: Redis) -> ChatSocketHub:
    """The per-process hub; created and closed by the application lifespan."""
    return RedisChatSocketHub(redis)


@cache
def _socket_error_boundary() -> ErrorBoundary:
    return ErrorBoundary(build_error_registry())


@dataclass(frozen=True)
class ChatSocketDeps:
    session_maker: async_sessionmaker[AsyncSession]
    redis: Redis
    object_storage: ObjectStorage
    event_registry: EventRegistry
    hub: ChatSocketHub
    limits: SocketLimits
    errors: ErrorBoundary

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.session_maker() as session:
            yield session

    def _registry(self) -> ChatSocketRegistryStore:
        return RedisChatRealtimeStore(self.redis)

    def _tokens(self, session: AsyncSession) -> AccessTokenService:
        return get_access_token_service(
            tokens=get_access_token_signer(),
            repository=get_auth_repository(session),
            account_reader=get_account_reader(session),
            access_state=get_access_state_store(self.redis),
            staff_activity=get_staff_activity_store(self.redis),
        )

    def open_socket(self, session: AsyncSession) -> OpenSocketUseCase:
        return OpenSocketUseCase(self._tokens(session), self._registry(), self.limits)

    def refresh_socket(self, session: AsyncSession) -> RefreshSocketUseCase:
        return RefreshSocketUseCase(self._tokens(session), self._registry(), self.limits)

    def subscribe_chat(self, session: AsyncSession) -> SubscribeChatUseCase:
        memberships = get_event_membership_reader(session)
        media = get_media_reader(session, self.object_storage)
        events = get_event_reader(session, memberships, media, get_place_catalog_reader(session))
        return SubscribeChatUseCase(
            SqlAlchemyChatRepository(session),
            events,
            memberships,
            get_block_reader(session),
            self._registry(),
            self.limits,
        )

    def unsubscribe_chat(self) -> UnsubscribeChatUseCase:
        return UnsubscribeChatUseCase(self._registry())

    def close_socket(self) -> CloseSocketUseCase:
        return CloseSocketUseCase(self._registry())

    def send_message(self, session: AsyncSession) -> SendMessageUseCase:
        media = get_media_reader(session, self.object_storage)
        return send_message_use_case(
            session=session,
            memberships=get_event_membership_reader(session),
            blocks=get_block_reader(session),
            people=get_person_reader(session, media),
            realtime=RedisChatRealtimeStore(self.redis),
            outbox=OutboxStore(session, self.event_registry),
        )

    def update_read_marker(self, session: AsyncSession) -> UpdateReadMarkerUseCase:
        return update_read_marker_use_case(
            session=session,
            memberships=get_event_membership_reader(session),
            blocks=get_block_reader(session),
            realtime=RedisChatRealtimeStore(self.redis),
            outbox=OutboxStore(session, self.event_registry),
            accounts=get_account_reader(session),
        )

    def error_body(self, error: ApplicationError) -> dict[str, Any]:
        """`ErrorResponse` of an application error, as the REST boundary answers it; an
        unregistered code or a detail the closed model rejects is `INTERNAL_ERROR`."""
        try:
            response = self.errors.error_response(
                error.code, presentation=error.presentation, context=error.details
            )
        except LookupError, ValueError:
            logger.error("chat_socket_error_unanswerable code=%s", error.code)
            return self.internal_error_body()
        return cast(dict[str, Any], json.loads(bytes(response.body)))

    def code_body(
        self,
        code: str,
        *,
        presentation: ErrorPresentation = ErrorPresentation.SNACKBAR,
        context: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        response = self.errors.error_response(code, presentation=presentation, context=context)
        return cast(dict[str, Any], json.loads(bytes(response.body)))

    def internal_error_body(self) -> dict[str, Any]:
        return self.code_body("INTERNAL_ERROR", presentation=ErrorPresentation.ALERT)


def get_chat_socket_deps(websocket: WebSocket) -> ChatSocketDeps:
    state = websocket.app.state
    settings = get_settings()
    return ChatSocketDeps(
        session_maker=state.session_maker,
        redis=state.redis,
        object_storage=state.object_storage,
        event_registry=state.event_registry,
        hub=state.chat_socket_hub,
        limits=SocketLimits(
            max_sockets_per_user=settings.chat_max_sockets_per_user,
            idle_close=timedelta(seconds=settings.chat_idle_close_seconds),
        ),
        errors=_socket_error_boundary(),
    )


ChatSocketDepsDep = Annotated[ChatSocketDeps, Depends(get_chat_socket_deps)]


@dataclass(frozen=True)
class SocketSendClaim:
    """The idempotency claim of a `send_message` frame: `replay` is the stored first answer, else
    `completion` records this one (scope `chats_send_message`, key `client_message_id`)."""

    replay: StoredResponse | None
    completion: ClaimedIdempotencyCompletion | None
    store: IdempotencyStore
    claim: IdempotencyClaim | None


async def claim_socket_send(
    session: AsyncSession, user_id: UUID, chat_id: UUID, client_message_id: UUID, text: str
) -> SocketSendClaim:
    """Claims the key as the common REST dependency does, over the same request hash as
    `POST /v1/chats/{chat_id}/messages` with the body `{"text": ...}`, so a frame and a REST retry
    with the same key replay each other (chats.md §2; Decision D-CHT-46). Raises
    `IDEMPOTENCY_KEY_REUSED` / `IDEMPOTENCY_KEY_IN_PROGRESS`."""
    store = IdempotencyStore(session)
    identity = IdempotencyIdentity(
        scope=SEND_MESSAGE_SCOPE, principal_id=user_id, key=client_message_id
    )
    body = json.dumps({"text": text}).encode()
    outcome = await store.begin(identity, compute_request_hash(body, {"chat_id": chat_id}))
    if isinstance(outcome, StoredResponse):
        return SocketSendClaim(replay=outcome, completion=None, store=store, claim=None)
    return SocketSendClaim(
        replay=None,
        completion=ClaimedIdempotencyCompletion(store, outcome),
        store=store,
        claim=outcome,
    )


async def release_socket_send(claim: SocketSendClaim) -> None:
    """Removes the key of a send that did not complete, as the REST dependency does."""
    if claim.claim is None or (claim.completion is not None and claim.completion.is_completed):
        return
    with anyio.CancelScope(shield=True):
        try:
            await claim.store.discard_unfinished(claim.claim)
        except Exception:
            logger.error(
                "idempotency_key_cleanup_failed scope=%s", SEND_MESSAGE_SCOPE, exc_info=True
            )
