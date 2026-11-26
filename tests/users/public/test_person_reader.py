import asyncio
from unittest.mock import AsyncMock

from app.modules.users.public.person_reader import InterimPersonReader


def test_person_refs_of_no_ids_read_nothing() -> None:
    session = AsyncMock()

    assert asyncio.run(InterimPersonReader(session).get_person_refs([])) == {}
    session.execute.assert_not_called()
