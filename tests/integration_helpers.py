import asyncio
import os
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import select, update

from app.common.authorization.redis_store import RedisAccessStateStore
from app.common.contracts.sessions import IssuedTokens, SessionDevice
from app.core.database import create_engine, create_session_maker
from app.core.dependencies import build_event_registry
from app.core.outbox.store import OutboxStore
from app.modules.auth.infrastructure.integrations.jwt_access_token_signer import (
    JwtAccessTokenSigner,
)
from app.modules.auth.infrastructure.integrations.opaque_refresh_token_generator import (
    OpaqueRefreshTokenGenerator,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import AuthSessionModel
from app.modules.auth.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAuthRepository,
)
from app.modules.auth.public.session_service import AuthSessionService
from app.modules.users.domain.enums import UserRole, UserStatus
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from app.modules.users.public.account_reader import UsersAccountReader

SEED_CITY_ID = UUID("2a28dc09-fb56-53ec-ad97-5bca5d84256a")


def app_profile_fields() -> dict[str, Any]:
    """The profile `ck_users_app_profile` requires of a role-`user` row (fixture data)."""
    return {
        "display_name": "Seed User",
        "date_of_birth": date(1990, 1, 1),
        "city_id": SEED_CITY_ID,
    }


@dataclass(frozen=True)
class AuthenticatedUser:
    id: UUID
    access_token: str
    refresh_token: str


async def seed_active_user(session_maker: Any) -> UUID:
    """Inserts an active app user without a session and returns its id (for async scenarios)."""
    user_id = uuid4()
    async with session_maker() as session:
        session.add(
            UserModel(
                **app_profile_fields(),
                id=user_id,
                role="user",
                status="active",
                authorization_version=1,
                created_at=datetime.now(UTC),
            )
        )
        await session.commit()
    return user_id


def auth_headers(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


def _run_db_operation(coro):
    async def runner():
        from app.core.config import get_settings

        settings = get_settings()
        engine = create_engine(
            settings.database_url_async,
            connect_timeout=settings.database_connect_timeout,
        )
        try:
            session_maker = create_session_maker(engine)
            async with session_maker() as session:
                return await coro(session)
        finally:
            await engine.dispose()

    return asyncio.run(runner())


def run_db_operation(operation):
    """Run `operation(session)` on a fresh engine against the integration database."""
    return _run_db_operation(operation)


INTEGRATION_DEVICE = SessionDevice(platform="ios", device_label="iPhone 15", app_version="1.0.0")


def _session_service(settings: Any, redis: Redis) -> AuthSessionService:
    events = build_event_registry()
    return AuthSessionService(
        repository_for=SqlAlchemyAuthRepository,
        account_reader_for=UsersAccountReader,
        outbox_for=lambda session: OutboxStore(session, events),
        tokens=JwtAccessTokenSigner(
            secret=settings.jwt_secret_key,
            algorithm=settings.jwt_algorithm,
            access_expire_minutes=settings.access_token_expire_minutes,
        ),
        refresh_tokens=OpaqueRefreshTokenGenerator(),
        access_state=RedisAccessStateStore(
            redis, ttl_seconds=settings.auth_access_state_cache_ttl_seconds
        ),
        refresh_expire_days=settings.refresh_token_expire_days,
    )


async def _issue_session(settings: Any, session, user_id: UUID) -> IssuedTokens:
    redis = Redis.from_url(settings.redis_url, decode_responses=False)
    try:
        return await _session_service(settings, redis).issue_session(
            session, user_id, INTEGRATION_DEVICE
        )
    finally:
        await redis.aclose()


def open_session(integration_settings: Any, user_id: UUID) -> IssuedTokens:
    """Open one more app session for a seeded user through `SessionService` (another device)."""

    async def command(session) -> IssuedTokens:
        issued = await _issue_session(integration_settings, session, user_id)
        await session.commit()
        return issued

    return _run_db_operation(command)


def create_authenticated_user(
    client: TestClient,
    integration_settings: Any,
    *,
    role: UserRole = UserRole.USER,
    status: UserStatus = UserStatus.ACTIVE,
) -> AuthenticatedUser:
    """Seed a users row (a complete app profile for role `user`) and open a session for it
    through `SessionService`."""
    user_id = uuid4()

    async def command(session) -> IssuedTokens:
        session.add(
            UserModel(
                **app_profile_fields(),
                id=user_id,
                role=role.value,
                status=status.value,
                authorization_version=1,
                created_at=datetime.now(UTC),
            )
        )
        await session.flush()
        issued = await _issue_session(integration_settings, session, user_id)
        await session.commit()
        return issued

    issued = _run_db_operation(command)
    return AuthenticatedUser(
        id=user_id,
        access_token=issued.access_token,
        refresh_token=issued.refresh_token,
    )


def set_user_role_and_status(
    _client: TestClient,
    user_id: UUID,
    *,
    role: UserRole,
    status: UserStatus,
) -> None:
    async def command(session) -> None:
        await session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(
                role=role.value,
                status=status.value,
                authorization_version=UserModel.authorization_version + 1,
            ),
        )
        await session.commit()

    _run_db_operation(command)


def count_active_sessions(_client: TestClient, user_id: UUID) -> int:
    async def query(session) -> int:
        result = await session.execute(
            select(AuthSessionModel.id).where(
                AuthSessionModel.user_id == user_id,
                AuthSessionModel.revoked_at.is_(None),
            ),
        )
        return len(result.scalars().all())

    return _run_db_operation(query)


def s3_store_configured() -> bool:
    """The Makefile passes the local stack's store; CI has no S3 service."""
    return bool(os.environ.get("TEST_S3_ENDPOINT_URL"))


class PassingStorageStub:
    """Stands in for the S3 store in tests that are not about S3 when no store is configured."""

    async def check_bucket(self) -> None:
        return None


def stub_storage_without_s3_store(application: Any) -> None:
    """Replace `object_storage` with a passing stub unless a real S3 store is configured."""
    if not s3_store_configured():
        application.state.object_storage = PassingStorageStub()


# The peer address TestClient reports; the guest limit counts it as is (it is not an IP).
TEST_CLIENT_PEER = "testclient"


def prefill_guest_limit(accepted: int | None = None) -> None:
    """Record `accepted` guest requests of the TestClient peer as made just now (default: one
    short of the limit), so a route test proves the 60th request passes and the 61st is refused
    with two real requests instead of 61. tests/auth/integration/test_guest_rate_limit_integration.py
    still makes all 61 requests against the counter itself."""
    from redis import Redis as SyncRedis

    from app.common.clock import utc_now
    from app.common.rate_limit.dependency import GUEST_LIMIT, GUEST_WINDOW, guest_ip_key
    from app.common.rate_limit.store import to_milliseconds
    from app.core.config import get_settings
    from app.core.security import get_identifier_hasher

    count = GUEST_LIMIT - 1 if accepted is None else accepted
    key = guest_ip_key(get_identifier_hasher().digest(TEST_CLIENT_PEER))
    now = to_milliseconds(utc_now())
    redis = SyncRedis.from_url(get_settings().redis_url)
    try:
        redis.zadd(key, {f"prefilled-{index}": now for index in range(count)})
        redis.pexpire(key, int(GUEST_WINDOW.total_seconds() * 1000))
    finally:
        redis.close()
