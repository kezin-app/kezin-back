import asyncio
from typing import cast

from app.modules.auth.application.dto import DeviceInfo, LoginResultDto
from app.modules.auth.application.use_cases.login_user import LoginUserUseCase
from app.modules.users.domain.interfaces.repositories import UserRepository
from tests.auth.login_request_fakes import (
    LoginRequestStoreSpy,
    PasswordHasherStub,
    UnitOfWorkSpy,
    UserRepositorySpy,
    make_user,
)


class OtpProviderSpy:
    def __init__(self, *, fail_send: bool = False) -> None:
        self.fail_send = fail_send
        self.sent_codes: list[dict[str, object]] = []

    def generate_otp_code(self) -> str:
        return "654321"

    async def send_otp_code(self, *, email: str, code: str, expires_in_seconds: int) -> None:
        if self.fail_send:
            raise RuntimeError("email provider failed")
        self.sent_codes.append(
            {"email": email, "code": code, "expires_in_seconds": expires_in_seconds}
        )


def make_device() -> DeviceInfo:
    return DeviceInfo(
        device_id="device-1",
        os="ios",
        os_version="17.0",
        model="iPhone",
        app_version="1.0.0",
    )


def execute_login(use_case: LoginUserUseCase, *, email: str = "USER@EXAMPLE.COM") -> LoginResultDto:
    return asyncio.run(use_case.execute(email, make_device()))


def test_login_user_writes_pending_otp_to_login_request_store() -> None:
    user = make_user()
    users = UserRepositorySpy(user)
    login_requests = LoginRequestStoreSpy()
    unit_of_work = UnitOfWorkSpy()
    otp_provider = OtpProviderSpy()
    use_case = LoginUserUseCase(
        login_requests,
        cast(UserRepository, users),
        PasswordHasherStub(),
        otp_provider,
        unit_of_work,
        otp_expire_seconds=300,
        otp_max_attempts=3,
        dev_otp_code=None,
    )

    result = execute_login(use_case)

    assert result.login_request_id.startswith("req_")
    assert login_requests.deleted_pending == [(user.id, "device-1")]
    assert len(login_requests.created_requests) == 1
    created = login_requests.created_requests[0]
    assert created["request_id"] == result.login_request_id
    assert created["otp_hash"] == "otp:654321"
    assert created["attempts_left"] == 3
    assert created["client_device_id"] == "device-1"
    assert created["platform"] == "ios"
    assert created["device_label"] == "iPhone"
    assert created["app_version"] == "1.0.0"
    assert otp_provider.sent_codes == [
        {"email": "user@example.com", "code": "654321", "expires_in_seconds": 300}
    ]
    assert unit_of_work.commits == 1
    assert unit_of_work.rollbacks == 0


def test_login_user_deletes_redis_request_when_otp_send_fails() -> None:
    user = make_user()
    login_requests = LoginRequestStoreSpy()
    unit_of_work = UnitOfWorkSpy()
    use_case = LoginUserUseCase(
        login_requests,
        cast(UserRepository, UserRepositorySpy(user)),
        PasswordHasherStub(),
        OtpProviderSpy(fail_send=True),
        unit_of_work,
        otp_expire_seconds=300,
        otp_max_attempts=3,
        dev_otp_code=None,
    )

    try:
        execute_login(use_case)
    except RuntimeError as exc:
        assert str(exc) == "email provider failed"
    else:
        raise AssertionError("Expected RuntimeError")

    assert len(login_requests.created_requests) == 1
    assert login_requests.deleted_requests == [login_requests.created_requests[0]["request_id"]]
    assert unit_of_work.commits == 0
    assert unit_of_work.rollbacks == 1
