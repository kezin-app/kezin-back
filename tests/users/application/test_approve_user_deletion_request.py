import asyncio
from typing import cast

import pytest

from app.common.contracts.sessions import SessionService
from app.modules.users.application.use_cases.approve_user_deletion_request import (
    ApproveUserDeletionRequestUseCase,
)
from app.modules.users.domain.enums import UserRole
from app.modules.users.domain.exceptions import InvalidUserStatusTransitionError
from tests.access_state import AccessStateStoreSpy
from tests.users.fakes import (
    DB_SESSION,
    SessionServiceSpy,
    UnitOfWorkSpy,
    UserRepositorySpy,
    make_user,
)


def test_admin_approval_requires_deletion_requested_status() -> None:
    async def scenario() -> None:
        admin = make_user(role=UserRole.ADMIN)
        user = make_user()
        repo = UserRepositorySpy({admin.id: admin, user.id: user})

        with pytest.raises(InvalidUserStatusTransitionError):
            await ApproveUserDeletionRequestUseCase(
                repo,
                cast(SessionService, SessionServiceSpy()),
                DB_SESSION,
                AccessStateStoreSpy(),
                UnitOfWorkSpy(),
            ).execute(
                admin.role,
                user.id,
            )

    asyncio.run(scenario())
