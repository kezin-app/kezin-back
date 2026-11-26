"""In-memory doubles for the template e-mail sign-in use case tests."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.modules.auth.domain.entities import LoginRequest
from app.modules.users.domain.entities import User
from app.modules.users.domain.enums import UserRole, UserStatus


class UnitOfWorkSpy:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class PasswordHasherStub:
    def hash_otp(self, code: str) -> str:
        return f"otp:{code}"

    def verify_otp(self, code: str, hashed: str) -> bool:
        return hashed == self.hash_otp(code)


class UserRepositorySpy:
    def __init__(self, user: User) -> None:
        self.user = user
        self.verified_users: list[tuple[UUID, bool]] = []

    async def get_by_email(self, email: str) -> User | None:
        return self.user if self.user.email == email else None

    async def get_by_id(self, user_id: UUID) -> User | None:
        return self.user if self.user.id == user_id else None

    async def get_or_create(self, email: str, now: datetime) -> User:
        self.user.email = email
        return self.user

    async def set_verified(self, user_id: UUID, value: bool) -> None:
        self.verified_users.append((user_id, value))
        self.user.is_verified = value


class LoginRequestStoreSpy:
    def __init__(self, login_request: LoginRequest | None = None) -> None:
        self.login_request = login_request
        self.deleted_pending: list[tuple[UUID, str]] = []
        self.created_requests: list[dict[str, object]] = []
        self.deleted_requests: list[str] = []
        self.updated_attempts: list[tuple[str, int]] = []
        self.consumed_requests: list[tuple[str, datetime]] = []

    async def delete_pending_logins(self, user_id: UUID, client_device_id: str) -> None:
        self.deleted_pending.append((user_id, client_device_id))

    async def create_login_request(
        self,
        *,
        request_id: str,
        user_id: UUID,
        client_device_id: str,
        platform: str,
        device_label: str | None,
        app_version: str | None,
        otp_hash: str,
        attempts_left: int,
        expires_at: datetime,
        created_at: datetime,
    ) -> None:
        self.created_requests.append(
            {
                "request_id": request_id,
                "user_id": user_id,
                "client_device_id": client_device_id,
                "platform": platform,
                "device_label": device_label,
                "app_version": app_version,
                "otp_hash": otp_hash,
                "attempts_left": attempts_left,
                "expires_at": expires_at,
                "created_at": created_at,
            }
        )
        self.login_request = LoginRequest(
            id=request_id,
            user_id=user_id,
            client_device_id=client_device_id,
            platform=platform,
            device_label=device_label,
            app_version=app_version,
            otp_hash=otp_hash,
            attempts_left=attempts_left,
            expires_at=expires_at,
            consumed_at=None,
        )

    async def get_login_request(self, request_id: str) -> LoginRequest | None:
        if self.login_request is None or self.login_request.id != request_id:
            return None
        return self.login_request

    async def mark_login_consumed(self, request_id: str, consumed_at: datetime) -> None:
        self.consumed_requests.append((request_id, consumed_at))
        if self.login_request is not None:
            self.login_request.consumed_at = consumed_at

    async def update_login_attempts(self, request_id: str, attempts_left: int) -> None:
        self.updated_attempts.append((request_id, attempts_left))
        if self.login_request is not None:
            self.login_request.attempts_left = attempts_left

    async def delete_login_request(self, request_id: str) -> None:
        self.deleted_requests.append(request_id)
        if self.login_request is not None and self.login_request.id == request_id:
            self.login_request = None


def make_user(*, email: str = "user@example.com", is_verified: bool = False) -> User:
    return User(
        id=uuid4(),
        email=email,
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        is_verified=is_verified,
        created_at=datetime.now(UTC),
    )
