from datetime import timedelta

from app.modules.chats.domain.rules.message_order import next_message_created_at
from tests.chats.fakes import NOW


def test_the_next_message_time_is_now_or_one_microsecond_after_the_previous() -> None:
    assert next_message_created_at(None, NOW) == NOW
    assert next_message_created_at(NOW - timedelta(seconds=1), NOW) == NOW
    assert next_message_created_at(NOW, NOW) == NOW + timedelta(microseconds=1)
    assert next_message_created_at(NOW + timedelta(seconds=1), NOW) == NOW + timedelta(
        seconds=1, microseconds=1
    )
