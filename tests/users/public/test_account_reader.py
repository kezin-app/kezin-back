import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.modules.users.public.account_reader import UsersAccountReader

_EMPTY_CALLS: list[tuple[str, Callable[[UsersAccountReader], Awaitable[Any]], Any]] = [
    ("get_account_summaries", lambda reader: reader.get_account_summaries([]), {}),
    ("get_languages", lambda reader: reader.get_languages([]), {}),
    ("get_notification_profiles", lambda reader: reader.get_notification_profiles([]), {}),
    ("list_staff_user_ids", lambda reader: reader.list_staff_user_ids([]), []),
    ("filter_erased", lambda reader: reader.filter_erased([]), frozenset()),
]


@pytest.mark.parametrize(
    ("method", "call", "expected"), _EMPTY_CALLS, ids=[name for name, _, _ in _EMPTY_CALLS]
)
def test_no_ids_read_nothing(
    method: str, call: Callable[[UsersAccountReader], Awaitable[Any]], expected: Any
) -> None:
    session = AsyncMock()

    assert asyncio.run(call(UsersAccountReader(session))) == expected
    session.execute.assert_not_called()
