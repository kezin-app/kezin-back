import logging
from collections.abc import Collection
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.access_tokens import AccessTokenService
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.chats.application.dto import SocketLimits
from app.modules.chats.application.operations.validate_socket_token_operation import (
    validate_socket_token,
)
from app.modules.chats.domain.exceptions import ChatSocketRefusedError
from app.modules.chats.domain.interfaces.stores import ChatSocketRegistryStore
from app.modules.chats.domain.rules.socket_session import CLOSE_UNAUTHORIZED, socket_live_until

logger = logging.getLogger(__name__)


class RefreshSocketUseCase:
    """Runs before every client frame of an open socket (Decision D-CHT-43).

    The handshake token is validated again, so a revoked session or an account that left
    `active` closes the socket (4401 / 4403) on its next frame; the token's user must not change.
    Then the socket and its subscriptions stay live in the registry for the idle window. A Redis
    failure of the registry write is logged and the frame is still handled: presence only
    decides who gets N9 (D-CHT-3).
    """

    def __init__(
        self,
        tokens: AccessTokenService,
        registry: ChatSocketRegistryStore,
        limits: SocketLimits,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._tokens = tokens
        self._registry = registry
        self._limits = limits
        self._clock = clock

    async def execute(
        self,
        token: str | None,
        user_id: UUID,
        connection_id: UUID,
        chat_ids: Collection[UUID],
    ) -> None:
        now = self._clock()
        claims = await validate_socket_token(self._tokens, token)
        if claims.user_id != user_id:
            raise ChatSocketRefusedError(CLOSE_UNAUTHORIZED)
        try:
            await self._registry.refresh_socket(
                user_id,
                connection_id,
                chat_ids,
                now=now,
                live_until=socket_live_until(now, self._limits.idle_close),
            )
        except DependencyUnavailableError:
            logger.warning("chat_socket_refresh_failed dependency=redis user_id=%s", user_id)
