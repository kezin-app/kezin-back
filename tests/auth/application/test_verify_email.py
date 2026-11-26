import asyncio
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.sessions import IssuedTokens, SessionDevice
from app.modules.auth.application.dto import TokenPairDto
from app.modules.auth.application.use_cases.verify_email import VerifyEmailUseCase
from app.modules.auth.domain.entities import LoginRequest
from app.modules.auth.domain.exceptions import InvalidOtpError
from app.modules.users.domain.interfaces.repositories import UserRepository
from tests.auth.login_request_fakes import (
    LoginRequestStoreSpy,
    PasswordHasherStub,
    UnitOfWorkSpy,
    UserRepositorySpy,
    make_user,
)

DB_SESSION = cast(AsyncSession, object())


class SessionServiceSpy:
    def __init__(self) -> None:
        self.issued: list[tuple[object, UUID, SessionDevice]] = []

    async def issue_session(
        self, session: AsyncSession, user_id: UUID, device: SessionDevice
    ) -> IssuedTokens:
        self.issued.append((session, user_id, device))
        now = datetime.now(UTC)
        return IssuedTokens(
            access_token=f"access:{user_id}",
            refresh_token=f"refresh:{user_id}",
            access_expires_at=now + timedelta(minutes=15),
            refresh_expires_at=now + timedelta(days=30),
            session_scope="full",
        )

    async def revoke_all_sessions(self, session: AsyncSession, user_id: UUID, reason: str) -> int:
        raise NotImplementedError


def execute_verify(
    use_case: VerifyEmailUseCase, *, email: str, code: str, request_id: str
) -> TokenPairDto:
    return asyncio.run(use_case.execute(email, code, request_id))


def test_verify_email_decrements_attempts_in_login_request_store_for_invalid_code() -> None:
    user = make_user(email="user@example.com")
    request_id = "req_existing"
    login_request = LoginRequest(
        id=request_id,
        user_id=user.id,
        client_device_id="device-1",
        platform="ios",
        device_label="iPhone",
        app_version="1.0.0",
        otp_hash="otp:111111",
        attempts_left=3,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
        consumed_at=None,
    )
    login_requests = LoginRequestStoreSpy(login_request)
    unit_of_work = UnitOfWorkSpy()
    sessions = SessionServiceSpy()
    use_case = VerifyEmailUseCase(
        login_requests,
        cast(UserRepository, UserRepositorySpy(user)),
        sessions,
        DB_SESSION,
        PasswordHasherStub(),
        unit_of_work,
        dev_otp_code=None,
    )

    try:
        execute_verify(use_case, email=user.email, code="222222", request_id=request_id)
    except InvalidOtpError:
        pass
    else:
        raise AssertionError("Expected InvalidOtpError")

    assert login_requests.updated_attempts == [(request_id, 2)]
    assert sessions.issued == []
    assert unit_of_work.commits == 1
    assert unit_of_work.rollbacks == 1


def test_verify_email_marks_login_request_consumed_and_creates_session() -> None:
    user = make_user(email="user@example.com", is_verified=False)
    request_id = "req_existing"
    login_requests = LoginRequestStoreSpy(
        LoginRequest(
            id=request_id,
            user_id=user.id,
            client_device_id="device-1",
            platform="android",
            device_label="Pixel 9",
            app_version="1.2.0",
            otp_hash="otp:111111",
            attempts_left=3,
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
            consumed_at=None,
        )
    )
    users = UserRepositorySpy(user)
    unit_of_work = UnitOfWorkSpy()
    sessions = SessionServiceSpy()
    use_case = VerifyEmailUseCase(
        login_requests,
        cast(UserRepository, users),
        sessions,
        DB_SESSION,
        PasswordHasherStub(),
        unit_of_work,
        dev_otp_code=None,
    )

    result = execute_verify(
        use_case, email="USER@EXAMPLE.COM", code="111111", request_id=request_id
    )

    assert result.access_token == f"access:{user.id}"
    assert result.refresh_token == f"refresh:{user.id}"
    assert login_requests.consumed_requests[0][0] == request_id
    assert users.verified_users == [(user.id, True)]
    assert sessions.issued == [
        (
            DB_SESSION,
            user.id,
            SessionDevice(platform="android", device_label="Pixel 9", app_version="1.2.0"),
        )
    ]
    assert unit_of_work.commits == 1
    assert unit_of_work.rollbacks == 0
