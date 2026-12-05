from collections.abc import Mapping
from typing import Any, Protocol
from uuid import UUID


class ChatSocketListener(Protocol):
    """One open chat socket as the hub sees it (chats-design "WebSocket")."""

    def deliver(self, frame: Mapping[str, Any]) -> None:
        """Take one frame published for the socket's user; never blocks."""
        ...

    def close(self, code: int) -> None:
        """Ask the socket to close with `code`; never blocks."""
        ...


class ChatSocketHub(Protocol):
    """The per-process registry of open sockets and the Redis listener that delivers what is
    published on `chats:user:{user_id}` (AD-13; Decision D-CHT-41)."""

    async def attach(self, user_id: UUID, listener: ChatSocketListener) -> None:
        """Deliver the user's frames to `listener` from now on; returns once the listener's
        Redis subscription is confirmed. Raises `DEPENDENCY_UNAVAILABLE` when it is not."""
        ...

    def detach(self, user_id: UUID, listener: ChatSocketListener) -> None: ...

    async def aclose(self) -> None: ...
