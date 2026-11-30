"""A staff session over the in-memory auth doubles, for the refresh, sign-out and me tests."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.common.contracts.people import PersonRefValue
from app.modules.auth.infrastructure.integrations.jwt_access_token_signer import (
    JwtAccessTokenSigner,
)
from app.modules.auth.infrastructure.integrations.opaque_refresh_token_generator import (
    OpaqueRefreshTokenGenerator,
)
from tests.access_state import AccessStateStoreSpy
from tests.auth.fakes import (
    JWT_ALGORITHM,
    JWT_SECRET,
    AccountReaderStub,
    InMemoryAuthRepository,
    OutboxSpy,
    StaffActivityStoreSpy,
    UnitOfWorkSpy,
    account,
    auth_session,
    staff_credentials,
)
from tests.auth.phone_verification_harness import PersonReaderStub

STAFF_NOW = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
REFRESH_TOKENS = OpaqueRefreshTokenGenerator()


def staff_token_signer() -> JwtAccessTokenSigner:
    return JwtAccessTokenSigner(secret=JWT_SECRET, algorithm=JWT_ALGORITHM, access_expire_minutes=5)


class StaffSessionWorld:
    """One staff member with one open staff session whose last activity was `idle_for` ago."""

    def __init__(
        self,
        *,
        role: str = "admin",
        status: str = "active",
        idle_for: timedelta | None = timedelta(minutes=10),
        **credentials: object,
    ) -> None:
        self.user_id = uuid4()
        self.refresh_token = REFRESH_TOKENS.generate()
        self.session = auth_session(
            self.user_id,
            kind="staff",
            refresh_token_hash=REFRESH_TOKENS.hash(self.refresh_token),
            expires_at=STAFF_NOW + timedelta(minutes=20),
        )
        self.repository = InMemoryAuthRepository(self.session)
        values: dict[str, object] = {"email": "anna@example.com"}
        values.update(credentials)
        self.repository.staff_credentials[self.user_id] = staff_credentials(
            self.user_id,
            **values,  # type: ignore[arg-type]
        )
        self.accounts = AccountReaderStub(account(self.user_id, role=role, status=status))
        self.people = PersonReaderStub(
            PersonRefValue(
                user_id=self.user_id,
                display_name="Anna Admin",
                avatar=None,
                is_deleted=False,
                is_commercial=False,
            )
        )
        self.outbox = OutboxSpy()
        self.access_state = AccessStateStoreSpy()
        self.activity = StaffActivityStoreSpy()
        if idle_for is not None:
            self.activity.recorded[self.session.id] = STAFF_NOW - idle_for
        self.unit_of_work = UnitOfWorkSpy()

    @property
    def row(self):  # type: ignore[no-untyped-def]
        return self.repository.sessions[self.session.id]

    def event_names(self) -> list[str]:
        return [event.name for event in self.outbox.events]
