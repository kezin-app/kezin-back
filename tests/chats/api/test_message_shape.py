"""Send (story 19-5, plain JSON stored as the idempotent answer) and history (story 19-4, the
API schema) serve one `ChatUserMessage` shape from the same `ChatUserMessageDto`, `created_at`
included: one UTC text with a `Z` suffix (Decision D-CHT-63)."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.common.contracts.people import PersonRefValue
from app.modules.chats.api.schemas import ChatUserMessage
from app.modules.chats.application.dto import ChatUserMessageDto
from app.modules.chats.application.mappers.chat_message_mapper import chat_user_message_body
from tests.chats.fakes import NOW
from tests.contract_bodies import assert_matches_contract_schema


@pytest.mark.parametrize(
    "created_at",
    [
        NOW,
        datetime(2026, 12, 5, 12, 0, 0, 123456, tzinfo=UTC),
    ],
)
def test_send_and_history_serve_the_same_user_message(created_at: datetime) -> None:
    dto = ChatUserMessageDto(
        message_id=uuid4(),
        chat_id=uuid4(),
        author=PersonRefValue(
            user_id=uuid4(), display_name="Dana", avatar=None, is_deleted=False, is_commercial=False
        ),
        author_is_organizer=True,
        is_own=True,
        text="see https://example.com",
        contains_link=True,
        created_at=created_at,
    )

    sent = chat_user_message_body(dto)
    listed = ChatUserMessage.from_dto(dto).model_dump(mode="json")

    assert_matches_contract_schema(sent, "ChatUserMessage")
    assert_matches_contract_schema(listed, "ChatUserMessage")
    assert sent == listed
    assert sent["created_at"].endswith("Z")
    assert datetime.fromisoformat(sent["created_at"]) == created_at
