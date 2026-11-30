"""Account deletion cleanup and the session purge with the real worker (story 2-8 matrix).

`users.user.deleted` v2 is emitted through the platform test helper, as users does not emit it
yet; the subscriber, the job and the registries are the ones the worker composes in
`app/core/dependencies.py`.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.events.envelope import EventEnvelope
from app.common.integrations.sms import SmsMessage, SmsReceipt
from app.core.dependencies import (
    build_event_registry,
    build_module_jobs,
    build_subscribers,
    get_sms_provider,
)
from app.core.jobs import ProcrastinateJobDeferrer, defer_job_now
from app.core.outbox.delivery import DeliveryOutcome, EventDelivery
from app.modules.auth.application.jobs import (
    PURGE_EXPIRED_SESSIONS_CRON,
    PURGE_EXPIRED_SESSIONS_JOB_NAME,
)
from app.modules.auth.application.subscribers import ERASE_DELETED_USER_SUBSCRIBER
from app.modules.auth.application.use_cases.purge_expired_sessions import (
    PurgeExpiredSessionsUseCase,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import (
    AuthIdentityModel,
    AuthSessionModel,
    AuthStaffCredentialModel,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAuthRepository,
)
from app.modules.users.domain.events import USER_DELETED, USER_DELETED_VERSION
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.integration_helpers import app_profile_fields
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

JOBS_LOGGER = "app.core.jobs"
SUBSCRIBERS_LOGGER = "app.modules.auth.application.subscribers"
DEVICE = {"platform": "android", "device_label": "Pixel 9"}


class _DiscardingSms:
    async def send(self, message: SmsMessage) -> SmsReceipt:
        return SmsReceipt(message_id="synthetic")


def _phone() -> str:
    return f"+7701{uuid4().int % 10**7:07d}"


def _harness(settings: Any) -> OutboxHarness:
    return OutboxHarness(
        settings,
        events=build_event_registry(),
        subscribers=build_subscribers(),
        jobs=build_module_jobs(),
    )


class Seeder:
    def __init__(self, session_maker: async_sessionmaker[AsyncSession]) -> None:
        self.session_maker = session_maker

    async def user(self, *, status: str = "active") -> UUID:
        user_id = uuid4()
        async with self.session_maker() as session:
            session.add(
                UserModel(
                    **app_profile_fields(),
                    id=user_id,
                    role="user",
                    status=status,
                    authorization_version=1,
                    created_at=datetime.now(UTC),
                )
            )
            await session.commit()
        return user_id

    async def identity(self, user_id: UUID, provider: str, subject: str) -> UUID:
        identity_id = uuid4()
        async with self.session_maker() as session:
            session.add(
                AuthIdentityModel(
                    id=identity_id,
                    user_id=user_id,
                    provider=provider,
                    subject=subject,
                    verified_at=datetime.now(UTC),
                )
            )
            await session.commit()
        return identity_id

    async def session(
        self,
        user_id: UUID,
        *,
        expires_at: datetime | None = None,
        revoked_at: datetime | None = None,
        kind: str = "app",
    ) -> UUID:
        session_id = uuid4()
        now = datetime.now(UTC)
        async with self.session_maker() as session:
            session.add(
                AuthSessionModel(
                    id=session_id,
                    user_id=user_id,
                    kind=kind,
                    platform="android",
                    scope="full",
                    device_label="Pixel 9",
                    app_version="1.0.0",
                    refresh_token_hash=uuid4().hex * 2,
                    last_active_at=now,
                    expires_at=expires_at or now + timedelta(days=30),
                    revoked_at=revoked_at,
                    revoke_reason=None if revoked_at is None else "sign_out",
                )
            )
            await session.commit()
        return session_id


async def _emit_deleted(
    harness: OutboxHarness,
    user_id: UUID,
    *,
    held_scopes: list[dict[str, Any]] | None = None,
) -> EventEnvelope:
    return await harness.emit(
        user_id,
        name=USER_DELETED,
        version=USER_DELETED_VERSION,
        payload={
            "user_id": user_id,
            "deleted_at": datetime.now(UTC),
            "held_scopes": held_scopes or [],
        },
    )


async def _identity_ids(harness: OutboxHarness, user_id: UUID) -> set[UUID]:
    rows = await harness.rows("SELECT id FROM auth_identities WHERE user_id = :u", u=user_id)
    return {row.id for row in rows}


async def _session_ids(harness: OutboxHarness, user_id: UUID | None = None) -> set[UUID]:
    rows = await harness.rows(
        "SELECT id FROM auth_sessions WHERE CAST(:u AS uuid) IS NULL OR user_id = :u",
        u=user_id,
    )
    return {row.id for row in rows}


async def _inbox(harness: OutboxHarness, outbox_id: UUID) -> int:
    return int(
        await harness.scalar(
            "SELECT count(*) FROM event_inbox WHERE subscriber = :s AND outbox_id = :o",
            s=ERASE_DELETED_USER_SUBSCRIBER,
            o=outbox_id,
        )
    )


# --- users.user.deleted ---------------------------------------------------------------------


def test_deleted_user_loses_every_identity_and_session(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    seed = Seeder(integration_session_maker)
    phone = _phone()

    async def scenario() -> None:
        deleted = await seed.user(status="deleted")
        await seed.identity(deleted, "phone", phone)
        await seed.identity(deleted, "google", f"google-{deleted.hex}")
        await seed.session(deleted)
        await seed.session(deleted, revoked_at=datetime.now(UTC) - timedelta(days=1))
        other = await seed.user()
        other_identity = await seed.identity(other, "phone", _phone())
        other_session = await seed.session(other)

        async with _harness(integration_settings) as harness:
            event = await _emit_deleted(harness, deleted)
            with caplog.at_level(logging.INFO, logger=SUBSCRIBERS_LOGGER):
                await harness.run_until_idle()

            assert await _identity_ids(harness, deleted) == set()
            assert await _session_ids(harness, deleted) == set()
            assert await _identity_ids(harness, other) == {other_identity}
            assert await _session_ids(harness, other) == {other_session}
            assert await _inbox(harness, event.outbox_id) == 1
            assert await harness.count("outbox_dead_letters") == 0

        messages = [record.getMessage() for record in caplog.records]
        assert (
            f"auth_deleted_user_erased user_id={deleted} outbox_id={event.outbox_id} "
            "identities=2 sessions=2 staff_credentials=0 kept=0"
        ) in messages
        assert phone not in caplog.text

    asyncio.run(scenario())


def test_deleted_staff_member_loses_the_credentials_and_the_email_is_free_again(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        staff = await seed.user(status="deleted")
        other = await seed.user()
        async with integration_session_maker() as session:
            for user_id, email in ((staff, "gone@example.com"), (other, "stays@example.com")):
                session.add(AuthStaffCredentialModel(user_id=user_id, email=email))
            await session.commit()
        await seed.session(staff, kind="staff")

        async with _harness(integration_settings) as harness:
            event = await _emit_deleted(harness, staff)
            with caplog.at_level(logging.INFO, logger=SUBSCRIBERS_LOGGER):
                await harness.run_until_idle()

            rows = await harness.rows("SELECT user_id FROM auth_staff_credentials")
            assert {row.user_id for row in rows} == {other}
            assert await _session_ids(harness, staff) == set()
            assert await _inbox(harness, event.outbox_id) == 1
            assert await harness.count("outbox_dead_letters") == 0

        assert any("staff_credentials=1" in record.getMessage() for record in caplog.records)
        assert "gone@example.com" not in caplog.text

    asyncio.run(scenario())


def test_redelivered_deletion_has_one_effect(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        deleted = await seed.user(status="deleted")
        await seed.identity(deleted, "phone", _phone())
        await seed.session(deleted)

        async with _harness(integration_settings) as harness:
            event = await _emit_deleted(harness, deleted)
            await harness.run_until_idle()
            assert await _session_ids(harness, deleted) == set()

            # A row written after the first effect shows whether the effect runs again.
            marker = await seed.session(deleted)
            async with harness.pool.connection() as connection:
                await ProcrastinateJobDeferrer(harness.runtime.job_app).defer_delivery(
                    connection,
                    subscriber=ERASE_DELETED_USER_SUBSCRIBER,
                    outbox_id=event.outbox_id,
                    event_name=event.name,
                    aggregate_id=event.aggregate_id,
                )
            await harness.run_until_idle()

            assert await _session_ids(harness, deleted) == {marker}
            assert await _inbox(harness, event.outbox_id) == 1
            assert await harness.count("outbox_dead_letters") == 0
            delivery = EventDelivery(harness.session_maker, harness.subscribers)
            outcome = await delivery.deliver(
                subscriber=ERASE_DELETED_USER_SUBSCRIBER,
                outbox_id=event.outbox_id,
                event_name=event.name,
                previous_attempts=0,
            )
            assert outcome is DeliveryOutcome.DUPLICATE
            assert await _session_ids(harness, deleted) == {marker}

    asyncio.run(scenario())


def test_deletion_of_a_user_without_rows_is_a_no_op_with_an_inbox_row(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        other = await seed.user()
        other_session = await seed.session(other)

        async with _harness(integration_settings) as harness:
            event = await _emit_deleted(harness, uuid4())
            await harness.run_until_idle()

            assert await _inbox(harness, event.outbox_id) == 1
            assert await harness.count("outbox_dead_letters") == 0
            assert await _session_ids(harness) == {other_session}

    asyncio.run(scenario())


def test_ids_held_for_module_auth_are_kept_and_other_modules_holds_are_ignored(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        deleted = await seed.user(status="deleted")
        held_identity = await seed.identity(deleted, "phone", _phone())
        await seed.identity(deleted, "apple", f"apple-{deleted.hex}")
        held_session = await seed.session(deleted)
        other_module_session = await seed.session(deleted)

        async with _harness(integration_settings) as harness:
            await _emit_deleted(
                harness,
                deleted,
                held_scopes=[
                    {
                        "hold_id": uuid4(),
                        "module": "auth",
                        "object_type": "identity",
                        "object_ids": [held_identity],
                    },
                    {
                        "hold_id": uuid4(),
                        "module": "auth",
                        "object_type": "session",
                        "object_ids": [held_session],
                    },
                    {
                        "hold_id": uuid4(),
                        "module": "media",
                        "object_type": "media",
                        "object_ids": [other_module_session],
                    },
                ],
            )
            await harness.run_until_idle()

            assert await _identity_ids(harness, deleted) == {held_identity}
            assert await _session_ids(harness, deleted) == {held_session}
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())


def test_a_phone_of_a_deleted_account_starts_a_new_registration(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    code = integration_settings.dev_otp_code
    if code is None:
        pytest.skip("the SMS verify flow needs DEV_OTP_CODE")
    application: Any = integration_client.app
    application.dependency_overrides[get_sms_provider] = _DiscardingSms
    phone = _phone()
    instance = f"synthetic-instance-{uuid4().hex[:16]}"

    async def delete_account() -> UUID:
        async with _harness(integration_settings) as harness:
            seed = Seeder(harness.session_maker)
            deleted = await seed.user(status="deleted")
            await seed.identity(deleted, "phone", phone)
            await seed.session(deleted)
            await _emit_deleted(harness, deleted)
            await harness.run_until_idle()
            remaining = await harness.rows(
                "SELECT user_id FROM auth_identities WHERE provider = 'phone' AND subject = :p",
                p=phone,
            )
            assert remaining == []
            return deleted

    try:
        asyncio.run(delete_account())
        requested = integration_client.post(
            "/v1/auth/sms-code",
            headers={"X-Client-Instance": instance},
            json={"phone": phone},
        )
        assert requested.status_code == 202, requested.text
        verified = integration_client.post(
            "/v1/auth/sms-code/verify",
            headers={"X-Client-Instance": instance, "Accept-Language": "en"},
            json={
                "otp_request_id": requested.json()["otp_request_id"],
                "code": code,
                "device": DEVICE,
            },
        )
    finally:
        application.dependency_overrides.pop(get_sms_provider, None)

    assert verified.status_code == 200, verified.text
    body = verified.json()
    assert body["outcome"] == "registration_required"
    assert body["identity_kind"] == "phone"


# --- auth.purge_expired_sessions ------------------------------------------------------------


def test_purge_job_deletes_only_sessions_ended_more_than_thirty_days_ago(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        now = datetime.now(UTC)
        user = await seed.user()
        revoked_31 = await seed.session(user, revoked_at=now - timedelta(days=31))
        revoked_29 = await seed.session(user, revoked_at=now - timedelta(days=29))
        expired_31 = await seed.session(user, expires_at=now - timedelta(days=31))
        expired_29 = await seed.session(user, expires_at=now - timedelta(days=29))
        staff_expired_31 = await seed.session(
            user, kind="staff", expires_at=now - timedelta(days=31)
        )
        active = await seed.session(user)

        async with _harness(integration_settings) as harness:
            with caplog.at_level(logging.INFO, logger=JOBS_LOGGER):
                for _ in range(2):
                    await defer_job_now(
                        harness.runtime.job_app, harness.jobs, PURGE_EXPIRED_SESSIONS_JOB_NAME
                    )
                    await harness.run_until_idle()

            remaining = await _session_ids(harness)
            assert remaining == {revoked_29, expired_29, active}
            assert not remaining & {revoked_31, expired_31, staff_expired_31}
            assert await harness.count("procrastinate_jobs") == 0

        succeeded = [
            record.getMessage()
            for record in caplog.records
            if record.getMessage().startswith(
                f"job_succeeded job={PURGE_EXPIRED_SESSIONS_JOB_NAME} "
            )
        ]
        assert len(succeeded) == 2

    asyncio.run(scenario())


def test_periodic_tick_purges_against_its_scheduled_time(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        tick = datetime(2026, 11, 25, 22, 0, tzinfo=UTC)
        user = await seed.user()
        before_cutoff = await seed.session(user, revoked_at=tick - timedelta(days=30, seconds=1))
        after_cutoff = await seed.session(user, revoked_at=tick - timedelta(days=29))

        async with _harness(integration_settings) as harness:
            await harness.runtime.job_app.tasks[PURGE_EXPIRED_SESSIONS_JOB_NAME].defer_async(
                timestamp=int(tick.timestamp())
            )
            await harness.run_until_idle()

            remaining = await _session_ids(harness)
            assert after_cutoff in remaining
            assert before_cutoff not in remaining

    asyncio.run(scenario())


def test_purge_deletes_every_ended_session_across_batches(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        now = datetime.now(UTC)
        user = await seed.user()
        for _ in range(5):
            await seed.session(user, revoked_at=now - timedelta(days=40))
        active = await seed.session(user)

        async with integration_session_maker() as session:
            deleted = await PurgeExpiredSessionsUseCase(
                SqlAlchemyAuthRepository(session),
                clock=lambda: now,
                batch_size=2,
            ).execute()
            await session.commit()

        assert deleted == 5
        async with integration_session_maker() as session:
            rows = await session.execute(AuthSessionModel.__table__.select())
            assert [row.id for row in rows] == [active]

    asyncio.run(scenario())


def test_purge_skips_a_session_another_transaction_holds(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        now = datetime.now(UTC)
        user = await seed.user()
        held = await seed.session(user, revoked_at=now - timedelta(days=40))
        free = await seed.session(user, revoked_at=now - timedelta(days=40))

        async with integration_session_maker() as holder:
            await holder.execute(
                select(AuthSessionModel.id).where(AuthSessionModel.id == held).with_for_update()
            )
            async with integration_session_maker() as session:
                async with asyncio.timeout(5):
                    deleted = await PurgeExpiredSessionsUseCase(
                        SqlAlchemyAuthRepository(session), clock=lambda: now
                    ).execute()
                await session.commit()
            await holder.rollback()

        assert deleted == 1
        async with integration_session_maker() as session:
            remaining = (await session.scalars(select(AuthSessionModel.id))).all()
        assert remaining == [held]
        assert free not in remaining


def test_worker_schedules_the_session_purge_daily_at_three_in_almaty(
    integration_settings: Any,
) -> None:
    from app.worker import build_runtime

    runtime = build_runtime(integration_settings)
    periodic = {
        periodic_task.task.name: periodic_task.cron
        for periodic_task in runtime.job_app.periodic_registry.periodic_tasks.values()
    }
    assert periodic[PURGE_EXPIRED_SESSIONS_JOB_NAME] == PURGE_EXPIRED_SESSIONS_CRON == "0 22 * * *"
    assert ERASE_DELETED_USER_SUBSCRIBER in {subscriber.name for subscriber in build_subscribers()}
