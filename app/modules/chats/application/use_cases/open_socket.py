from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.access_tokens import AccessTokenService
from app.modules.chats.application.dto import OpenedSocketDto, SocketLimits
from app.modules.chats.application.operations.validate_socket_token_operation import (
    validate_socket_token,
)
from app.modules.chats.domain.exceptions import ChatSocketRefusedError
from app.modules.chats.domain.interfaces.stores import ChatSocketRegistryStore
from app.modules.chats.domain.rules.socket_session import (
    CLOSE_TOO_MANY_SOCKETS,
    socket_live_until,
)


class OpenSocketUseCase:
    """The handshake of `chats_connect_socket` (chats.yaml; BRQ-09 S1, A7, AC12; AD-13).

    One clock reading. Order: the token through `AccessTokenService` (4401 for a missing,
    invalid, expired or revoked token; 4403 for a staff token, a restricted session or an account
    that is not active), then the socket registry (4429 past `max_sockets_per_user` live sockets).
    A Redis or PostgreSQL failure propagates; the socket closes with 1011.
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

    async def execute(self, token: str | None, connection_id: UUID) -> OpenedSocketDto:
        now = self._clock()
        claims = await validate_socket_token(self._tokens, token)
        registered = await self._registry.register_socket(
            claims.user_id,
            connection_id,
            now=now,
            live_until=socket_live_until(now, self._limits.idle_close),
            limit=self._limits.max_sockets_per_user,
        )
        if not registered:
            raise ChatSocketRefusedError(CLOSE_TOO_MANY_SOCKETS)
        return OpenedSocketDto(user_id=claims.user_id, expires_at=claims.expires_at)
