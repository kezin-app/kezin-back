import pytest

from app.modules.chats.domain.exceptions import ChatMessageInvalidLengthError
from app.modules.chats.domain.rules.message_text import (
    contains_link,
    message_preview,
    normalize_message_text,
)


def test_the_text_is_trimmed_and_kept_otherwise_as_written() -> None:
    assert normalize_message_text("  Hi,\n  see you  ") == "Hi,\n  see you"


@pytest.mark.parametrize("text", ["", "   ", "\n", "a" * 2001, " " + "a" * 2001])
def test_blank_or_longer_than_2000_after_trimming_is_invalid(text: str) -> None:
    with pytest.raises(ChatMessageInvalidLengthError) as raised:
        normalize_message_text(text)
    assert raised.value.code == "CHAT_MESSAGE_INVALID_LENGTH"


def test_2000_characters_after_trimming_are_allowed() -> None:
    assert normalize_message_text("  " + "a" * 2000 + "  ") == "a" * 2000


@pytest.mark.parametrize(
    "text",
    ["https://kezin.kz", "http://x.io/a?b=1", "www.example.org", "see kezin.kz/e/1", "t.me/kezin"],
)
def test_links_are_detected(text: str) -> None:
    assert contains_link(text) is True


@pytest.mark.parametrize("text", ["see you at 7.30", "ok... fine", "a.b", "no links here"])
def test_plain_text_has_no_link(text: str) -> None:
    assert contains_link(text) is False


def test_the_preview_is_at_most_60_characters() -> None:
    assert message_preview("a" * 59) == "a" * 59
    assert message_preview("b" * 61) == "b" * 60
