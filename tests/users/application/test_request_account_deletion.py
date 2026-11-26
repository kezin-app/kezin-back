import asyncio
from typing import cast

from app.common.contracts.sessions import SessionService
from app.modules.users.application.use_cases.approve_user_deletion_request import (
    ApproveUserDeletionRequestUseCase,
)
from app.modules.users.application.use_cases.request_account_deletion import (
    RequestAccountDeletionUseCase,
)
from app.modules.users.domain.enums import UserRole, UserStatus
from tests.access_state import AccessStateStoreSpy
from tests.users.fakes import (
    DB_SESSION,
    SessionServiceSpy,
    UnitOfWorkSpy,
    UserRepositorySpy,
    make_user,
)


def test_account_deletion_request_and_admin_approval_soft_delete_user() -> None:
    async def scenario() -> None:
        admin = make_user(role=UserRole.ADMIN)
        user = make_user()
        repo = UserRepositorySpy({admin.id: admin, user.id: user})
        sessions = SessionServiceSpy()

        access_state = AccessStateStoreSpy()
        requested = await RequestAccountDeletionUseCase(
            repo, access_state, UnitOfWorkSpy()
        ).execute(user.id)
        approved = await ApproveUserDeletionRequestUseCase(
            repo,
            cast(SessionService, sessions),
            DB_SESSION,
            access_state,
            UnitOfWorkSpy(),
        ).execute(
            admin.role,
            user.id,
        )

        assert requested.status == UserStatus.DELETION_REQUESTED
        assert approved.status == UserStatus.DELETED
        assert sessions.revoked == [(DB_SESSION, user.id, "account_status")]

    asyncio.run(scenario())
