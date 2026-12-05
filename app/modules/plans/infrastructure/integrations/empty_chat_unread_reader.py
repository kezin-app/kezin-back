"""INTERIM (epic 18): stands in for chats `ChatUnreadReader` until the chats epic (epic 19).

No chat entry is known yet, so every item of My events has no chat entry and the tab badge is 0
(plans-design.md "Interim adapters"). The chats epic binds its real reader in
`app/core/dependencies.py` and deletes this file.
"""

from collections.abc import Mapping, Sequence
from uuid import UUID

from app.common.contracts.chat_unread import ChatUnreadInfo


class EmptyChatUnreadReader:
    """INTERIM (epic 18): stands in for chats `ChatUnreadReader` until epic 19."""

    async def get_unread(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, ChatUnreadInfo]:
        return {}
