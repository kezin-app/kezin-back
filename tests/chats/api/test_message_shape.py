"""Send (story 19-5, plain JSON stored as the idempotent answer) and history (story 19-4, the
API schema) serve one `ChatUserMessage` shape from the same `ChatUserMessageDto`."""

from datetime import datetime
from uuid import uuid4

from app.common.contracts.people import PersonRefValue
from app.modules.chats.api.schemas import ChatUserMessage
from app.modules.chats.application.dto import ChatUserMessageDto
from app.modules.chats.application.mappers.chat_message_mapper import chat_user_message_body
from tests.chats.fakes import NOW
from tests.contract_bodies import assert_matches_contract_schema


def test_send_and_history_serve_the_same_user_message() -> None:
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
        created_at=NOW,
    )

    sent = chat_user_message_body(dto)
    listed = ChatUserMessage.from_dto(dto).model_dump(mode="json")

    assert_matches_contract_schema(sent, "ChatUserMessage")
    assert_matches_contract_schema(listed, "ChatUserMessage")
    assert sent.keys() == listed.keys()
    assert {k: v for k, v in sent.items() if k != "created_at"} == {
        k: v for k, v in listed.items() if k != "created_at"
    }
    assert datetime.fromisoformat(sent["created_at"]) == datetime.fromisoformat(
        listed["created_at"]
    )
