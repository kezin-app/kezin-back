from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID


@dataclass(frozen=True)
class RealtimeFrame:
    """One server frame of `/v1/chats/ws` (chats.yaml `ChatSocketServerFrame`) for one user."""

    user_id: UUID
    frame: Mapping[str, Any]  # JSON-ready


class ChatRealtimeStore(Protocol):
    """Redis state of the realtime channel and the send limit (chats.md §2; chats-design
    "Placement"). Every method raises `DEPENDENCY_UNAVAILABLE` when Redis fails."""

    async def hit_send_rate(
        self, author_id: UUID, *, now: datetime, limit: int, window: timedelta, pause: timedelta
    ) -> datetime | None:
        """Record one send of the author unless paused or the window already holds `limit`
        sends; the send that finds the window full starts the pause (`chats:pause:{author_id}`).
        None when recorded, else `retry_at`."""
        ...

    async def list_present_user_ids(
        self, chat_id: UUID, user_ids: Collection[UUID], *, now: datetime
    ) -> frozenset[UUID]:
        """The users of `user_ids` with a live socket subscribed to the chat (D-CHT-20)."""
        ...

    async def list_connected_user_ids(self, user_ids: Collection[UUID]) -> frozenset[UUID]:
        """The users of `user_ids` with at least one live socket (`chats:sockets:{user_id}`)."""
        ...

    async def publish(self, frames: Sequence[RealtimeFrame]) -> None:
        """Publish each frame on `chats:user:{user_id}` (AD-13)."""
        ...


class ChatSocketRegistryStore(Protocol):
    """The Redis socket registry and the subscribed-chat presence (chats.md §2 "Realtime
    presence"; Decision D-CHT-41). `chats:sockets:{user_id}` holds the user's live sockets and
    `chats:presence:{chat_id}` the subscribed ones, each scored by `live_until`. Every method
    raises `DEPENDENCY_UNAVAILABLE` when Redis fails."""

    async def register_socket(
        self,
        user_id: UUID,
        connection_id: UUID,
        *,
        now: datetime,
        live_until: datetime,
        limit: int,
    ) -> bool:
        """Add the socket unless the user already holds `limit` live sockets; False then."""
        ...

    async def refresh_socket(
        self,
        user_id: UUID,
        connection_id: UUID,
        chat_ids: Collection[UUID],
        *,
        now: datetime,
        live_until: datetime,
    ) -> None:
        """Keep the socket and its subscriptions in `chat_ids` live until `live_until`."""
        ...

    async def remove_presence(self, chat_id: UUID, user_id: UUID, connection_id: UUID) -> None: ...

    async def remove_user_presence(self, chat_id: UUID, user_id: UUID) -> None:
        """Remove every socket of the user from the chat's presence (the user lost the chat;
        Decision D-CHT-56)."""
        ...

    async def unregister_socket(
        self, user_id: UUID, connection_id: UUID, chat_ids: Collection[UUID]
    ) -> None:
        """Remove the socket and its subscriptions in `chat_ids`."""
        ...
