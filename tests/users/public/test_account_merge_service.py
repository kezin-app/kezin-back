import asyncio
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.common.contracts.account_merge import AccountMergeNotAllowed
from app.modules.users.public.account_merge_service import InterimAccountMergeService


def test_merge_into_the_same_account_is_refused_without_reading() -> None:
    repository_for = Mock()
    user_id = uuid4()

    with pytest.raises(AccountMergeNotAllowed):
        asyncio.run(
            InterimAccountMergeService(repository_for).close_provisional_account(
                AsyncMock(), user_id, user_id
            )
        )
    repository_for.assert_not_called()
