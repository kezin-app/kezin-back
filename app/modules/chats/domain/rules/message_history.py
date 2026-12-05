"""How chat history is paged and what each stored message renders as (chats.yaml
`chats_list_messages`, `ChatMessage`; BRQ-09 S1 step 4, A3, A11, 4.7)."""

from typing import Final

from app.modules.chats.domain.entities import ChatMessage
from app.modules.chats.domain.enums import MessageStatus

HISTORY_SORT_KEY: Final = "created_at"


def renders_as_removed(message: ChatMessage) -> bool:
    """A user message removed by a moderator renders as `removed_by_moderator`, without its text
    (BRQ-09 A11). Messages hidden at triage never reach rendering: history omits them for every
    member, the author included (Q-CHATS-4)."""
    return message.status == MessageStatus.REMOVED_BY_MODERATOR
