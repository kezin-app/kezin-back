import asyncio
from unittest.mock import AsyncMock

import pytest

from app.modules.users.public.person_reader import InterimPersonReader


def test_person_refs_of_no_ids_read_nothing() -> None:
    session = AsyncMock()

    assert asyncio.run(InterimPersonReader(session).get_person_refs([])) == {}
    session.execute.assert_not_called()


def test_interim_adapter_docstring_starts_with_the_interim_marker() -> None:
    assert (InterimPersonReader.__doc__ or "").startswith("INTERIM (epic 2):")


def test_search_is_not_implemented_before_users_story_5() -> None:
    with pytest.raises(NotImplementedError, match="users story 5") as raised:
        asyncio.run(InterimPersonReader(AsyncMock()).search_by_display_name("Ali", 0, 10))

    assert "PersonReader.search_by_display_name" in str(raised.value)
