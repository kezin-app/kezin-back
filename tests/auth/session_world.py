"""One user with sessions on in-memory doubles, for the sign-out, sessions list and session
ending use case tests (story 2-3)."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from app.common.pagination.schemas import BaseListRequest
from app.modules.auth.application.use_cases.list_sessions import ListSessionsUseCase
from app.modules.auth.application.use_cases.revoke_session import RevokeSessionUseCase
from app.modules.auth.application.use_cases.sign_out import SignOutUseCase
from app.modules.auth.domain.entities import AuthSession
from tests.access_state import AccessStateStoreSpy
from tests.auth.fakes import InMemoryAuthRepository, OutboxSpy, UnitOfWorkSpy, auth_session

NOW = datetime(2026, 11, 25, 9, 30, tzinfo=UTC)


class World:
    def __init__(self, sessions_of_user: int = 2) -> None:
        self.user_id = uuid4()
        self.other_user_id = uuid4()
        self.sessions = [
            replace(
                auth_session(self.user_id, expires_at=NOW + timedelta(days=10)),
                created_at=NOW - timedelta(days=index + 1),
                last_active_at=NOW - timedelta(hours=10 - index),
            )
            for index in range(sessions_of_user)
        ]
        self.foreign = auth_session(self.other_user_id, expires_at=NOW + timedelta(days=10))
        self.repository = InMemoryAuthRepository(*self.sessions, self.foreign)
        self.outbox = OutboxSpy()
        self.access_state = AccessStateStoreSpy()
        self.unit_of_work = UnitOfWorkSpy()

    @property
    def current(self) -> AuthSession:
        return self.sessions[0]

    def row(self, session_id: UUID) -> AuthSession:
        return self.repository.sessions[session_id]

    def sign_out(self, scope: str) -> None:
        use_case = SignOutUseCase(
            self.repository,
            self.outbox,
            self.access_state,
            self.unit_of_work,
            clock=lambda: NOW,
        )
        asyncio.run(use_case.execute(self.user_id, self.current.id, scope))  # type: ignore[arg-type]

    def revoke(self, session_id: UUID) -> None:
        use_case = RevokeSessionUseCase(
            self.repository,
            self.outbox,
            self.access_state,
            self.unit_of_work,
            clock=lambda: NOW,
        )
        asyncio.run(use_case.execute(self.user_id, self.current.id, session_id))

    def list(self, **request: object):
        use_case = ListSessionsUseCase(self.repository, clock=lambda: NOW)
        return asyncio.run(
            use_case.execute(self.user_id, self.current.id, BaseListRequest.model_validate(request))
        )
