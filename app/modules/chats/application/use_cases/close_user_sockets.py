import logging
from uuid import UUID

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.chats.application.dto import AfterCommit
from app.modules.chats.application.mappers.chat_message_mapper import socket_close_frame
from app.modules.chats.domain.interfaces.stores import ChatRealtimeStore, RealtimeFrame

logger = logging.getLogger(__name__)


class CloseUserSocketsUseCase:
    """Close every chat socket of a user, in every API process (chats.md §2 "Realtime presence",
    §6.2; rubric F20; Decision D-CHT-55).

    The worker holds no socket: after the delivery commits, it publishes the internal
    `socket_close` frame on `chats:user:{user_id}`; each process's hub hands it to that user's
    sockets, which close with `code` and free their registry and presence entries themselves.
    Nothing is written and no clock is read. A Redis failure is logged: the socket then closes
    on its next frame, when the token is validated again (D-CHT-43).
    """

    def __init__(self, realtime: ChatRealtimeStore, after_commit: AfterCommit) -> None:
        self._realtime = realtime
        self._after_commit = after_commit

    async def execute(self, user_id: UUID, code: int) -> None:
        async def publish() -> None:
            try:
                await self._realtime.publish([RealtimeFrame(user_id, socket_close_frame(code))])
            except DependencyUnavailableError:
                logger.warning(
                    "chat_socket_close_publish_failed dependency=redis user_id=%s", user_id
                )

        self._after_commit(publish)
