import asyncio
from unittest.mock import AsyncMock

from app.modules.users.public.account_reader import InterimAccountReader


def test_account_summaries_of_no_ids_read_nothing() -> None:
    session = AsyncMock()

    assert asyncio.run(InterimAccountReader(session).get_account_summaries([])) == {}
    session.execute.assert_not_called()
