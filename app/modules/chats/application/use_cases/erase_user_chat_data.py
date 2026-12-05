import logging
from collections.abc import Collection, Mapping, Sequence
from typing import Any
from uuid import UUID

from app.modules.chats.domain.interfaces.repositories import ChatRepository

logger = logging.getLogger(__name__)

MODULE = "chats"


def held_message_ids(held_scopes: Sequence[Mapping[str, Any]]) -> frozenset[UUID]:
    """The ids of the held scopes that belong to this module."""
    return frozenset(
        UUID(str(object_id))
        for scope in held_scopes
        if scope.get("module") == MODULE
        for object_id in scope.get("object_ids", [])
    )


class EraseUserChatDataUseCase:
    """Erasure of a deleted account in chats (chats.md §2, §6.2; BRQ-09 A11; BRQ-02 S5.3, A8;
    BR-141; AD-4).

    `users.user.deleted` deletes the user's read markers in every chat. The user's messages stay
    unchanged and render as "Deleted user" through `PersonRef.is_deleted`, held or not
    (Decision D-CHT-1). A later marker write is refused by `filter_erased` in
    `UpdateReadMarkerUseCase` (Decision D-CHT-50). `users.legal_hold.released` for module chats
    changes nothing stored: no column carries an anonymized state, and the messages already
    render as "Deleted user" (Decision D-CHT-1, D-CHT-51). Both are idempotent; neither commits:
    the worker commits the effect with the inbox row.
    """

    def __init__(self, chats: ChatRepository) -> None:
        self._chats = chats

    async def erase(self, user_id: UUID, held_scopes: Sequence[Mapping[str, Any]]) -> int:
        deleted = await self._chats.delete_read_markers_of_user(user_id)
        logger.info(
            "chat_user_erased user_id=%s read_markers_deleted=%s held_messages=%s",
            user_id,
            deleted,
            len(held_message_ids(held_scopes)),
        )
        return deleted

    async def release(self, user_id: UUID, module: str, object_ids: Collection[UUID]) -> None:
        if module != MODULE:
            return
        logger.info(
            "chat_held_messages_released user_id=%s messages=%s",
            user_id,
            len(object_ids),
        )
