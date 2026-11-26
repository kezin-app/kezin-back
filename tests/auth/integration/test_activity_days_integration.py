"""`auth_user_activity_days` on PostgreSQL and Redis (story 2-10 matrix).

Sign-in goes through `SessionService`, refresh through the refresh use case and the API, the
purge through the job handler, and the counts through `ActiveUserCountReader`.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.authorization.redis_store import RedisAccessStateStore
from app.common.contracts.active_users import KzActiveUserCount
from app.common.contracts.sessions import SessionDevice
from app.core.database import SqlAlchemyUnitOfWork
from app.core.dependencies import build_event_registry, build_module_jobs
from app.core.outbox.store import OutboxStore
from app.modules.auth.application.jobs import (
    PURGE_ACTIVITY_DAYS_JOB_NAME,
    purge_activity_days_job,
)
from app.modules.auth.application.use_cases.refresh_token import RefreshTokenUseCase
from app.modules.auth.domain.interfaces.integrations import AccessTokenPayload, SignedAccessToken
from app.modules.auth.domain.rules.activity_days import activity_day
from app.modules.auth.infrastructure.integrations.jwt_access_token_signer import (
    JwtAccessTokenSigner,
)
from app.modules.auth.infrastructure.integrations.opaque_refresh_token_generator import (
    OpaqueRefreshTokenGenerator,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import (
    AuthIdentityModel,
    AuthSessionModel,
    UserActivityDayModel,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAuthRepository,
)
from app.modules.auth.public.active_user_count_reader import AuthActiveUserCountReader
from app.modules.auth.public.session_service import AuthSessionService
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from app.modules.users.public.account_reader import InterimAccountReader
from app.modules.users.public.consent_status_reader import InterimConsentStatusReader
from tests.integration_helpers import device_payload, get_user_id_by_email

pytestmark = pytest.mark.integration

# 09:30 UTC is 14:30 in Almaty.
NOW = datetime(2026, 11, 25, 9, 30, tzinfo=UTC)
TODAY = date(2026, 11, 25)
DEVICE = SessionDevice(platform="android", device_label="Pixel 9", app_version="1.0.0")
REFRESH_TOKENS = OpaqueRefreshTokenGenerator()
KZ_PHONE = "+77011234567"


class FailingAccessTokenSigner(JwtAccessTokenSigner):
    """Signing fails after the activity row was written, so the refresh rolls back."""

    def create_access_token(self, payload: AccessTokenPayload) -> SignedAccessToken:
        raise RuntimeError("synthetic signing failure")


def _tokens(settings: Any) -> JwtAccessTokenSigner:
    return JwtAccessTokenSigner(
        secret=settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
        access_expire_minutes=15,
    )


class Stack:
    """Real auth components over the test database and Redis, with a settable clock."""

    def __init__(
        self, settings: Any, session_maker: async_sessionmaker[AsyncSession], redis: Redis
    ) -> None:
        self.settings = settings
        self.session_maker = session_maker
        self.redis = redis
        self.events = build_event_registry()
        self.now = NOW

    async def seed_user(self, *, provider: str | None = None, subject: str | None = None) -> UUID:
        user_id = uuid4()
        async with self.session_maker() as session:
            session.add(
                UserModel(
                    id=user_id,
                    email=f"{user_id.hex}@seed.invalid",
                    role="user",
                    status="active",
                    authorization_version=1,
                    is_verified=True,
                    created_at=NOW,
                )
            )
            if provider is not None:
                session.add(
                    AuthIdentityModel(
                        user_id=user_id,
                        provider=provider,
                        subject=subject or f"{provider}-{user_id.hex}",
                        verified_at=NOW,
                    )
                )
            await session.commit()
        return user_id

    def session_service(self) -> AuthSessionService:
        return AuthSessionService(
            repository_for=SqlAlchemyAuthRepository,
            account_reader_for=InterimAccountReader,
            outbox_for=lambda session: OutboxStore(session, self.events),
            tokens=_tokens(self.settings),
            refresh_tokens=REFRESH_TOKENS,
            access_state=RedisAccessStateStore(self.redis, ttl_seconds=60),
            refresh_expire_days=30,
            clock=lambda: self.now,
        )

    async def sign_in(self, user_id: UUID) -> str:
        async with self.session_maker() as session:
            issued = await self.session_service().issue_session(session, user_id, DEVICE)
            await session.commit()
        return issued.refresh_token

    async def refresh(
        self, refresh_token: str, *, tokens: JwtAccessTokenSigner | None = None
    ) -> str:
        async with self.session_maker() as session:
            use_case = RefreshTokenUseCase(
                SqlAlchemyAuthRepository(session),
                InterimAccountReader(session),
                InterimConsentStatusReader(),
                OutboxStore(session, self.events),
                tokens or _tokens(self.settings),
                REFRESH_TOKENS,
                RedisAccessStateStore(self.redis, ttl_seconds=60),
                SqlAlchemyUnitOfWork(session),
                refresh_expire_days=30,
                clock=lambda: self.now,
            )
            result = await use_case.execute(refresh_token)
        return result.tokens.refresh_token

    async def add_days(self, user_id: UUID, *days: date, is_kz: bool = True) -> None:
        async with self.session_maker() as session:
            for day in days:
                session.add(UserActivityDayModel(day=day, user_id=user_id, is_kz=is_kz))
            await session.commit()

    async def rows(self) -> list[tuple[date, UUID, bool]]:
        async with self.session_maker() as session:
            result = await session.execute(
                select(
                    UserActivityDayModel.day,
                    UserActivityDayModel.user_id,
                    UserActivityDayModel.is_kz,
                ).order_by(UserActivityDayModel.day, UserActivityDayModel.user_id)
            )
            return [tuple(row) for row in result.all()]  # type: ignore[misc]

    async def count_day(self, day: date) -> KzActiveUserCount:
        async with self.session_maker() as session:
            reader = AuthActiveUserCountReader(session, clock=lambda: NOW)
            return await reader.count_kz_active_users(day)

    async def count_month(self, month: str) -> int:
        async with self.session_maker() as session:
            reader = AuthActiveUserCountReader(session, clock=lambda: NOW)
            return await reader.count_kz_active_users_in_month(month)


def _run(
    settings: Any,
    session_maker: async_sessionmaker[AsyncSession],
    scenario: Callable[[Stack], Awaitable[None]],
) -> None:
    async def runner() -> None:
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        try:
            await scenario(Stack(settings, session_maker, redis))
        finally:
            await redis.aclose()
            await session_maker.kw["bind"].dispose()

    asyncio.run(runner())


def test_first_sign_in_of_the_day_records_one_kz_row(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(stack: Stack) -> None:
        user_id = await stack.seed_user(provider="phone", subject=KZ_PHONE)

        await stack.sign_in(user_id)
        await stack.sign_in(user_id)

        assert await stack.rows() == [(TODAY, user_id, True)]

    _run(integration_settings, integration_session_maker, scenario)


def test_a_rolled_back_sign_in_records_nothing(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(stack: Stack) -> None:
        user_id = await stack.seed_user(provider="phone", subject=KZ_PHONE)
        async with stack.session_maker() as session:
            await stack.session_service().issue_session(session, user_id, DEVICE)
            await session.rollback()

        assert await stack.rows() == []

    _run(integration_settings, integration_session_maker, scenario)


def test_five_refreshes_on_one_day_keep_one_row_and_count_once(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(stack: Stack) -> None:
        user_id = await stack.seed_user(provider="phone", subject=KZ_PHONE)
        token = await stack.sign_in(user_id)
        for step in range(5):
            stack.now = NOW + timedelta(minutes=15 * (step + 1))
            token = await stack.refresh(token)

        assert await stack.rows() == [(TODAY, user_id, True)]
        assert (await stack.count_day(TODAY)).count == 1

    _run(integration_settings, integration_session_maker, scenario)


def test_refreshes_at_23_59_and_00_01_almaty_record_two_days(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(stack: Stack) -> None:
        user_id = await stack.seed_user(provider="phone", subject=KZ_PHONE)
        stack.now = datetime(2026, 11, 25, 18, 0, tzinfo=UTC)
        token = await stack.sign_in(user_id)

        stack.now = datetime(2026, 11, 25, 18, 59, tzinfo=UTC)
        assert activity_day(stack.now) == date(2026, 11, 25)
        token = await stack.refresh(token)
        stack.now = datetime(2026, 11, 25, 19, 1, tzinfo=UTC)
        assert activity_day(stack.now) == date(2026, 11, 26)
        await stack.refresh(token)

        assert await stack.rows() == [
            (date(2026, 11, 25), user_id, True),
            (date(2026, 11, 26), user_id, True),
        ]

    _run(integration_settings, integration_session_maker, scenario)


@pytest.mark.parametrize(
    ("provider", "subject"),
    [("google", "google-subject-1"), ("phone", "+491512345678"), (None, None)],
    ids=["google-only", "non-kz-phone", "no-identity"],
)
def test_users_without_a_kz_phone_record_is_kz_false(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
    provider: str | None,
    subject: str | None,
) -> None:
    async def scenario(stack: Stack) -> None:
        user_id = await stack.seed_user(provider=provider, subject=subject)
        token = await stack.sign_in(user_id)
        stack.now = NOW + timedelta(days=1)
        await stack.refresh(token)

        assert await stack.rows() == [
            (TODAY, user_id, False),
            (TODAY + timedelta(days=1), user_id, False),
        ]
        assert (await stack.count_day(TODAY)).count == 0

    _run(integration_settings, integration_session_maker, scenario)


def test_a_refresh_that_fails_after_the_insert_leaves_no_row(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(stack: Stack) -> None:
        user_id = await stack.seed_user(provider="phone", subject=KZ_PHONE)
        token = await stack.sign_in(user_id)
        stack.now = NOW + timedelta(days=1)

        with pytest.raises(RuntimeError, match="synthetic signing failure"):
            await stack.refresh(
                token,
                tokens=FailingAccessTokenSigner(
                    secret=stack.settings.jwt_secret_key,
                    algorithm=stack.settings.jwt_algorithm,
                    access_expire_minutes=15,
                ),
            )

        assert await stack.rows() == [(TODAY, user_id, True)]
        async with stack.session_maker() as session:
            row = (
                await session.execute(
                    select(AuthSessionModel).where(AuthSessionModel.user_id == user_id)
                )
            ).scalar_one()
        assert row.refresh_token_hash == REFRESH_TOKENS.hash(token)

    _run(integration_settings, integration_session_maker, scenario)


def test_day_count_counts_kz_users_of_that_day_only(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(stack: Stack) -> None:
        for _ in range(3):
            await stack.sign_in(await stack.seed_user(provider="phone", subject=_kz_phone()))
        await stack.sign_in(await stack.seed_user(provider="phone", subject="+491512345678"))
        await stack.add_days(uuid4(), TODAY - timedelta(days=1))

        result = await stack.count_day(TODAY)

        assert result == KzActiveUserCount(count=3, method_version="auth-activity-v1")
        assert (await stack.count_day(TODAY + timedelta(days=1))).count == 0

    _run(integration_settings, integration_session_maker, scenario)


def test_month_count_counts_a_user_active_on_ten_days_once(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(stack: Stack) -> None:
        regular = uuid4()
        await stack.add_days(regular, *(date(2026, 11, day) for day in range(1, 11)))
        await stack.add_days(uuid4(), date(2026, 11, 30))
        await stack.add_days(uuid4(), date(2026, 11, 15), is_kz=False)
        await stack.add_days(uuid4(), date(2026, 10, 31), date(2026, 12, 1))

        assert await stack.count_month("2026-11") == 2
        assert await stack.count_month("2026-12") == 1
        assert await stack.count_month("2027-01") == 0
        with pytest.raises(ValueError):
            await stack.count_month("2026-11-01")
        with pytest.raises(ValueError, match="35-day activity window"):
            await stack.count_month("2026-10")
        with pytest.raises(ValueError, match="35-day activity window"):
            await stack.count_day(TODAY - timedelta(days=36))
        assert (await stack.count_day(TODAY - timedelta(days=35))).count == 0

    _run(integration_settings, integration_session_maker, scenario)


def test_purge_job_deletes_rows_older_than_thirty_five_days(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def scenario(stack: Stack) -> None:
        today = TODAY
        old, kept, edge = uuid4(), uuid4(), uuid4()
        await stack.add_days(old, today - timedelta(days=36))
        await stack.add_days(kept, today - timedelta(days=34))
        await stack.add_days(edge, today - timedelta(days=35))
        assert PURGE_ACTIVITY_DAYS_JOB_NAME in {job.name for job in build_module_jobs()}
        job = purge_activity_days_job(SqlAlchemyAuthRepository, clock=lambda: NOW)

        with caplog.at_level(logging.INFO, logger="app.modules.auth.application.jobs"):
            for _ in range(2):
                async with stack.session_maker() as session:
                    await job.handler(session, {})
                    await session.commit()

        assert [
            record.getMessage()
            for record in caplog.records
            if record.name == "app.modules.auth.application.jobs"
        ] == ["auth_activity_days_purged deleted=1", "auth_activity_days_purged deleted=0"]
        assert await stack.rows() == sorted(
            [
                (today - timedelta(days=34), kept, True),
                (today - timedelta(days=35), edge, True),
            ]
        )

    _run(integration_settings, integration_session_maker, scenario)


def test_api_refreshes_record_one_row_per_day(
    integration_client: TestClient, integration_settings: Any
) -> None:
    if integration_settings.dev_otp_code is None:
        pytest.skip("Needs DEV_OTP_CODE in the test environment")
    email = f"activity-{uuid4().hex}@example.com"
    login = integration_client.post(
        "/v1/auth/login", json={"email": email, "device": device_payload()}
    )
    assert login.status_code == 202
    verify = integration_client.post(
        "/v1/auth/verify-email",
        json={
            "email": email,
            "code": integration_settings.dev_otp_code,
            "login_request_id": login.json()["login_request_id"],
        },
    )
    assert verify.status_code == 200
    token = verify.json()["refresh_token"]
    day_before = activity_day(datetime.now(UTC))
    for _ in range(5):
        response = integration_client.post("/v1/auth/refresh", json={"refresh_token": token})
        assert response.status_code == 200
        token = response.json()["tokens"]["refresh_token"]
    user_id = get_user_id_by_email(integration_client, email)

    async def rows() -> list[tuple[date, bool]]:
        from app.core.database import create_engine, create_session_maker

        engine = create_engine(
            integration_settings.database_url_async,
            connect_timeout=integration_settings.database_connect_timeout,
        )
        try:
            async with create_session_maker(engine)() as session:
                result = await session.execute(
                    select(UserActivityDayModel.day, UserActivityDayModel.is_kz).where(
                        UserActivityDayModel.user_id == user_id
                    )
                )
                return [tuple(row) for row in result.all()]  # type: ignore[misc]
        finally:
            await engine.dispose()

    day_after = activity_day(datetime.now(UTC))
    recorded = asyncio.run(rows())
    # The calls may straddle Almaty midnight: then each side of it has at most one row.
    assert {day for day, _ in recorded} <= {day_before, day_after}
    assert len(recorded) == len({day for day, _ in recorded}) >= 1
    assert all(is_kz is False for _, is_kz in recorded)
    if day_before == day_after:
        assert recorded == [(day_before, False)]


_kz_numbers = iter(range(10_000_000, 99_999_999))


def _kz_phone() -> str:
    return f"+770{next(_kz_numbers)}"
