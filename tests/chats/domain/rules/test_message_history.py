from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.modules.chats.domain.entities import ChatMessage
from app.modules.chats.domain.enums import MessageKind, MessageStatus
from app.modules.chats.domain.rules.message_history import renders_as_removed


@pytest.mark.parametrize(
    ("status", "removed"),
    [
        (MessageStatus.SENT, False),
        (MessageStatus.HIDDEN_PENDING_REVIEW, False),
        (MessageStatus.REMOVED_BY_MODERATOR, True),
    ],
)
def test_only_a_message_removed_by_a_moderator_renders_as_removed(
    status: MessageStatus, removed: bool
) -> None:
    message = ChatMessage(
        id=uuid4(),
        chat_id=uuid4(),
        kind=MessageKind.USER,
        author_id=uuid4(),
        system_event=None,
        text="hello",
        contains_link=False,
        client_message_id=None,
        status=status,
        created_at=datetime(2026, 12, 5, tzinfo=UTC),
    )

    assert renders_as_removed(message) is removed
