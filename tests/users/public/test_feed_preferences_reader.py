import asyncio
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.modules.users.public.feed_preferences_reader import UsersFeedPreferencesReader


def test_an_unknown_user_raises_lookup_error() -> None:
    result = MagicMock()
    result.one_or_none.return_value = None
    session = AsyncMock()
    session.execute.return_value = result

    with pytest.raises(LookupError):
        asyncio.run(UsersFeedPreferencesReader(session).get_feed_preferences(uuid4()))
