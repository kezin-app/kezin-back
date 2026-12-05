"""When a read marker moves (story 19-6; Decision D-CHT-26)."""

from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

from app.modules.chats.domain.entities import ChatMessage, ChatReadMarker
from app.modules.chats.domain.enums import MessageKind, MessageStatus
from app.modules.chats.domain.rules.read_marker import moves_forward
from tests.chats.fakes import NOW

AUTHOR = uuid4()
MESSAGE = ChatMessage(
    id=uuid4(),
    chat_id=uuid4(),
    kind=MessageKind.USER,
    author_id=AUTHOR,
    system_event=None,
    text="Hello",
    contains_link=False,
    client_message_id=None,
    status=MessageStatus.SENT,
    created_at=NOW,
)


def test_the_marker_moves_only_to_a_later_message() -> None:
    marker = ChatReadMarker(
        chat_id=MESSAGE.chat_id,
        user_id=uuid4(),
        last_read_message_id=MESSAGE.id,
        last_read_created_at=NOW,
        updated_at=NOW,
    )

    assert moves_forward(None, MESSAGE)
    assert moves_forward(marker, replace(MESSAGE, created_at=NOW + timedelta(microseconds=1)))
    assert not moves_forward(marker, MESSAGE)
    assert not moves_forward(marker, replace(MESSAGE, created_at=NOW - timedelta(seconds=1)))
