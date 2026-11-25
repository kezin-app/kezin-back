"""Recording and purge of `auth_user_activity_days` with in-memory doubles (story 2-10)."""

import asyncio
import logging
from datetime import UTC, date, datetime, timedelta
from typing import cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.sessions import SessionDevice
from app.modules.auth.application.jobs import (
    PURGE_ACTIVITY_DAYS_CRON,
    PURGE_ACTIVITY_DAYS_JOB_NAME,
    purge_activity_days_job,
)
from app.modules.auth.application.use_cases.purge_activity_days import PurgeActivityDaysUseCase
from app.modules.auth.application.use_cases.refresh_token import RefreshTokenUseCase
from app.modules.auth.domain.exceptions import SessionRevokedError
from app.modules.auth.infrastructure.integrations.opaque_refresh_token_generator import (
    OpaqueRefreshTokenGenerator,
)
from app.modules.auth.public.session_service import AuthSessionService
from tests.access_state import AccessStateStoreSpy
from tests.auth.fakes import (
    AccountReaderStub,
    ConsentReaderStub,
    InMemoryAuthRepository,
    OutboxSpy,
    UnitOfWorkSpy,
    account,
    auth_session,
    token_service,
)

# 09:30 UTC is 14:30 in Almaty.
NOW = datetime(2026, 11, 25, 9, 30, tzinfo=UTC)
TODAY = date(2026, 11, 25)
DEVICE = SessionDevice(platform="ios", device_label="iPhone 15", app_version="1.0.0")
DB_SESSION = cast(AsyncSession, object())
REFRESH_TOKENS = OpaqueRefreshTokenGenerator()


def _session_service(
    repository: InMemoryAuthRepository, accounts: AccountReaderStub, now: datetime = NOW
) -> AuthSessionService:
    return AuthSessionService(
        repository_for=lambda session: repository,
        account_reader_for=lambda session: accounts,
        outbox_for=lambda session: OutboxSpy(),
        tokens=token_service(),
        refresh_tokens=REFRESH_TOKENS,
        access_state=AccessStateStoreSpy(),
        refresh_expire_days=30,
        clock=lambda: now,
    )


class Refresher:
    """One user's session refreshed by the use case at a moving clock."""

    def __init__(self, *, kind: str = "app", phone: str | None = None) -> None:
        self.account = account()
        self.repository = InMemoryAuthRepository()
        if phone is not None:
            self.repository.phones[self.account.user_id] = phone
        self.refresh_token = REFRESH_TOKENS.generate()
        self.session = auth_session(
            self.account.user_id,
            kind=kind,
            refresh_token_hash=REFRESH_TOKENS.hash(self.refresh_token),
            expires_at=NOW + timedelta(days=30),
        )
        self.repository.sessions[self.session.id] = self.session
        self.unit_of_work = UnitOfWorkSpy()
        self.now = NOW

    def refresh(self) -> None:
        use_case = RefreshTokenUseCase(
            self.repository,
            AccountReaderStub(self.account),
            ConsentReaderStub(),
            OutboxSpy(),
            token_service(),
            REFRESH_TOKENS,
            AccessStateStoreSpy(),
            self.unit_of_work,
            refresh_expire_days=30,
            clock=lambda: self.now,
        )
        result = asyncio.run(use_case.execute(self.refresh_token))
        self.refresh_token = result.tokens.refresh_token

    @property
    def user_id(self) -> UUID:
        return self.account.user_id


@pytest.mark.parametrize(
    ("phone", "is_kz"),
    [("+77011234567", True), ("+491512345678", False), (None, False)],
)
def test_issue_session_records_the_day_with_is_kz_from_the_phone(
    phone: str | None, is_kz: bool
) -> None:
    summary = account()
    repository = InMemoryAuthRepository()
    if phone is not None:
        repository.phones[summary.user_id] = phone
    service = _session_service(repository, AccountReaderStub(summary))

    asyncio.run(service.issue_session(DB_SESSION, summary.user_id, DEVICE))
    asyncio.run(service.issue_session(DB_SESSION, summary.user_id, DEVICE))

    assert repository.activity_days == {(TODAY, summary.user_id): is_kz}


def test_issue_session_records_the_almaty_day_not_the_utc_day() -> None:
    summary = account()
    repository = InMemoryAuthRepository()
    late_evening_utc = datetime(2026, 11, 25, 19, 30, tzinfo=UTC)
    service = _session_service(repository, AccountReaderStub(summary), now=late_evening_utc)

    asyncio.run(service.issue_session(DB_SESSION, summary.user_id, DEVICE))

    assert list(repository.activity_days) == [(date(2026, 11, 26), summary.user_id)]


def test_repeated_refreshes_on_one_day_keep_one_row() -> None:
    refresher = Refresher(phone="+77011234567")

    for minutes in range(5):
        refresher.now = NOW + timedelta(minutes=15 * minutes)
        refresher.refresh()

    assert refresher.repository.activity_days == {(TODAY, refresher.user_id): True}


def test_refreshes_around_almaty_midnight_record_two_days() -> None:
    refresher = Refresher(phone="+77011234567")

    refresher.now = datetime(2026, 11, 25, 18, 59, tzinfo=UTC)
    refresher.refresh()
    refresher.now = datetime(2026, 11, 25, 19, 1, tzinfo=UTC)
    refresher.refresh()

    assert set(refresher.repository.activity_days) == {
        (date(2026, 11, 25), refresher.user_id),
        (date(2026, 11, 26), refresher.user_id),
    }


def test_a_staff_session_refresh_records_nothing() -> None:
    refresher = Refresher(kind="staff", phone="+77011234567")

    refresher.refresh()

    assert refresher.repository.activity_days == {}


def test_a_refused_refresh_records_nothing() -> None:
    refresher = Refresher(phone="+77011234567")
    refresher.repository.sessions[refresher.session.id] = auth_session(
        refresher.user_id,
        session_id=refresher.session.id,
        refresh_token_hash=refresher.session.refresh_token_hash,
        revoked_at=NOW - timedelta(minutes=1),
    )

    with pytest.raises(SessionRevokedError):
        refresher.refresh()

    assert refresher.repository.activity_days == {}
    assert refresher.unit_of_work.rollbacks == 1


def _repository_with_days(*ages: int) -> InMemoryAuthRepository:
    repository = InMemoryAuthRepository()
    for age in ages:
        repository.activity_days[(TODAY - timedelta(days=age), uuid4())] = True
    return repository


def test_purge_deletes_rows_older_than_thirty_five_days_only() -> None:
    repository = _repository_with_days(0, 34, 35, 36, 60)
    use_case = PurgeActivityDaysUseCase(repository, clock=lambda: NOW)

    assert asyncio.run(use_case.execute()) == 2
    assert sorted((TODAY - day).days for day, _ in repository.activity_days) == [0, 34, 35]
    assert asyncio.run(use_case.execute()) == 0


def test_purge_measures_age_from_the_almaty_day() -> None:
    repository = _repository_with_days(35, 36)
    # 19:30 UTC on the 25th is already the 26th in Almaty, so the 35-day row is now 36 days old.
    evening = datetime(2026, 11, 25, 19, 30, tzinfo=UTC)

    asyncio.run(PurgeActivityDaysUseCase(repository, clock=lambda: evening).execute())

    assert repository.activity_days == {}


def test_purge_job_is_daily_and_logs_only_the_count(caplog: pytest.LogCaptureFixture) -> None:
    repository = _repository_with_days(1, 40)
    sessions_used: list[object] = []

    def repository_for(session: AsyncSession) -> InMemoryAuthRepository:
        sessions_used.append(session)
        return repository

    job = purge_activity_days_job(repository_for, clock=lambda: NOW)
    with caplog.at_level(logging.INFO, logger="app.modules.auth.application.jobs"):
        asyncio.run(job.handler(DB_SESSION, {}))

    assert job.name == PURGE_ACTIVITY_DAYS_JOB_NAME == "auth.purge_activity_days"
    assert job.cron == PURGE_ACTIVITY_DAYS_CRON == "30 22 * * *"
    assert sessions_used == [DB_SESSION]
    assert len(repository.activity_days) == 1
    assert [record.getMessage() for record in caplog.records] == [
        "auth_activity_days_purged deleted=1"
    ]


def test_a_periodic_run_purges_against_its_tick_not_the_clock() -> None:
    repository = _repository_with_days(35, 36)
    # The tick is 09:30 UTC on the 25th; the retry runs on the 26th in Almaty.
    retry_clock = datetime(2026, 11, 25, 19, 30, tzinfo=UTC)
    job = purge_activity_days_job(lambda session: repository, clock=lambda: retry_clock)

    asyncio.run(job.handler(DB_SESSION, {"timestamp": int(NOW.timestamp())}))

    assert [(TODAY - day).days for day, _ in repository.activity_days] == [35]
