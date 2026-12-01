"""Jobs users declares (users.md §7). The composition root builds them with their repositories
and `app/worker.py` registers them."""

import logging
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.identity import IdentityReader
from app.common.contracts.open_matters import OpenMattersReader
from app.common.contracts.personal_data_export import PersonalDataExportProvider
from app.common.contracts.sessions import SessionService
from app.common.contracts.staff_alerts import StaffAlertService
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.common.events.jobs import JobDefinition
from app.common.events.outbox import EventOutbox
from app.modules.users.application.use_cases.build_data_export import BuildDataExportUseCase
from app.modules.users.application.use_cases.expire_data_exports import ExpireDataExportsUseCase
from app.modules.users.application.use_cases.expire_identity_flags import (
    ExpireIdentityFlagsUseCase,
)
from app.modules.users.application.use_cases.process_account_deletions import (
    ProcessAccountDeletionsUseCase,
)
from app.modules.users.application.use_cases.release_held_scopes import ReleaseHeldScopesUseCase
from app.modules.users.domain.interfaces.integrations import DataExportStorageSource
from app.modules.users.domain.interfaces.repositories import (
    AccountDeletionRepository,
    AccountHoldRepository,
    ConsentRepository,
    DataExportRepository,
    IdentityFlagRepository,
    UnitOfWork,
)
from app.modules.users.domain.rules.data_export import BUILD_DATA_EXPORT_JOB_NAME
from app.modules.users.domain.rules.legal_holds import RELEASE_HELD_SCOPES_JOB_NAME

logger = logging.getLogger(__name__)

EXPIRE_IDENTITY_FLAGS_JOB_NAME: Final = "users.expire_identity_flags"
# Daily at 22:30 UTC (03:30 in Almaty).
EXPIRE_IDENTITY_FLAGS_CRON: Final = "30 22 * * *"
PROCESS_ACCOUNT_DELETIONS_JOB_NAME: Final = "users.process_account_deletions"
# Every 15 minutes (users.md §7).
PROCESS_ACCOUNT_DELETIONS_CRON: Final = "*/15 * * * *"
# Daily at 22:45 UTC (03:45 in Almaty); a hold release also requests a run (users.md §7).
RELEASE_HELD_SCOPES_CRON: Final = "45 22 * * *"
EXPIRE_DATA_EXPORTS_JOB_NAME: Final = "users.expire_data_exports"
# Hourly (users.md §7).
EXPIRE_DATA_EXPORTS_CRON: Final = "0 * * * *"


def _run_clock(clock: Clock, args: Mapping[str, Any]) -> Clock:
    """A periodic run uses its scheduled tick, so a retry uses the same cutoff."""
    tick = args.get("timestamp")
    if tick is None:
        return clock
    at = datetime.fromtimestamp(int(tick), tz=UTC)
    return lambda: at


def expire_identity_flags_job(
    repository_for: Callable[[AsyncSession], IdentityFlagRepository], *, clock: Clock = utc_now
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        expiry = await ExpireIdentityFlagsUseCase(
            repository_for(session), clock=_run_clock(clock, args)
        ).execute()
        logger.info(
            "users_identity_flags_expired flags_deleted=%s age_reviews_deleted=%s",
            expiry.flags_deleted,
            expiry.age_reviews_deleted,
        )

    return JobDefinition(
        name=EXPIRE_IDENTITY_FLAGS_JOB_NAME, handler=run, cron=EXPIRE_IDENTITY_FLAGS_CRON
    )


def process_account_deletions_job(
    *,
    holds_for: Callable[[AsyncSession], AccountHoldRepository],
    deletions_for: Callable[[AsyncSession], AccountDeletionRepository],
    exports_for: Callable[[AsyncSession], DataExportRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    unit_of_work_for: Callable[[AsyncSession], UnitOfWork],
    storage: DataExportStorageSource,
    delete_idempotency_keys: Callable[[AsyncSession, UUID], Awaitable[int]],
    open_matters: OpenMattersReader,
    working_days_for: Callable[[AsyncSession], WorkingDayCalendarReader],
    sessions: SessionService,
    access_state: AccessStateStore,
    alerts: StaffAlertService | None = None,
    clock: Clock = utc_now,
) -> JobDefinition:
    """The erasure job. Its own session only lists the requests; every request is erased in a
    session of its own on the same engine, so one failing request never undoes another. It
    runs on the real clock, not the tick: `deleted_at` is the moment of the erasure. It opens one
    store client per run, to delete the erased users' export files."""

    async def run(session: AsyncSession, _args: Mapping[str, Any]) -> None:
        engine = session.bind
        if not isinstance(engine, AsyncEngine):
            raise RuntimeError(
                f"{PROCESS_ACCOUNT_DELETIONS_JOB_NAME} needs a session bound to an engine "
                "to open one session per request"
            )
        async with storage.open() as store:
            await ProcessAccountDeletionsUseCase(
                deletions_for(session),
                unit_of_work_for(session),
                async_sessionmaker(engine, expire_on_commit=False),
                holds_for=holds_for,
                deletions_for=deletions_for,
                exports_for=exports_for,
                storage=store,
                outbox_for=outbox_for,
                unit_of_work_for=unit_of_work_for,
                delete_idempotency_keys=delete_idempotency_keys,
                open_matters=open_matters,
                working_days=working_days_for(session),
                sessions=sessions,
                access_state=access_state,
                alerts=alerts,
                clock=clock,
            ).execute()

    return JobDefinition(
        name=PROCESS_ACCOUNT_DELETIONS_JOB_NAME, handler=run, cron=PROCESS_ACCOUNT_DELETIONS_CRON
    )


def build_data_export_job(
    *,
    exports_for: Callable[[AsyncSession], DataExportRepository],
    consents_for: Callable[[AsyncSession], ConsentRepository],
    identities_for: Callable[[AsyncSession], IdentityReader],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    providers: Mapping[str, PersonalDataExportProvider],
    storage: DataExportStorageSource,
    clock: Clock = utc_now,
) -> JobDefinition:
    """The export build, requested through the outbox with `export_id`. It runs on the real
    clock: `ready_at` is the moment the file was written. It opens one store client per run."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        async with storage.open() as store:
            await BuildDataExportUseCase(
                exports_for(session),
                consents_for(session),
                identities_for(session),
                providers,
                store,
                outbox_for(session),
                clock=clock,
            ).execute(UUID(str(args["export_id"])))

    return JobDefinition(name=BUILD_DATA_EXPORT_JOB_NAME, handler=run)


def expire_data_exports_job(
    *,
    exports_for: Callable[[AsyncSession], DataExportRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    unit_of_work_for: Callable[[AsyncSession], UnitOfWork],
    storage: DataExportStorageSource,
    clock: Clock = utc_now,
) -> JobDefinition:
    """The hourly expiry. Its own session only lists the exports; every export is expired in a
    session of its own on the same engine, so one failing delete never undoes another. It opens
    one store client per run."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        engine = session.bind
        if not isinstance(engine, AsyncEngine):
            raise RuntimeError(
                f"{EXPIRE_DATA_EXPORTS_JOB_NAME} needs a session bound to an engine "
                "to open one session per export"
            )
        async with storage.open() as store:
            await ExpireDataExportsUseCase(
                exports_for(session),
                unit_of_work_for(session),
                async_sessionmaker(engine, expire_on_commit=False),
                store,
                exports_for=exports_for,
                outbox_for=outbox_for,
                unit_of_work_for=unit_of_work_for,
                clock=_run_clock(clock, args),
            ).execute()

    return JobDefinition(
        name=EXPIRE_DATA_EXPORTS_JOB_NAME, handler=run, cron=EXPIRE_DATA_EXPORTS_CRON
    )


def release_held_scopes_job(
    *,
    deletions_for: Callable[[AsyncSession], AccountDeletionRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    unit_of_work_for: Callable[[AsyncSession], UnitOfWork],
    open_matters: OpenMattersReader,
    clock: Clock = utc_now,
) -> JobDefinition:
    """The release of held scopes, requested through the outbox when a hold is released and run
    daily to catch the scopes that ended with a case. Its own session only lists the
    `partially_held` requests; every request is handled in a session of its own on the same
    engine, so one failing request never undoes another. It runs on the real clock: `released_at`
    is the moment the scope was released."""

    async def run(session: AsyncSession, _args: Mapping[str, Any]) -> None:
        engine = session.bind
        if not isinstance(engine, AsyncEngine):
            raise RuntimeError(
                f"{RELEASE_HELD_SCOPES_JOB_NAME} needs a session bound to an engine "
                "to open one session per request"
            )
        await ReleaseHeldScopesUseCase(
            deletions_for(session),
            unit_of_work_for(session),
            async_sessionmaker(engine, expire_on_commit=False),
            deletions_for=deletions_for,
            outbox_for=outbox_for,
            unit_of_work_for=unit_of_work_for,
            open_matters=open_matters,
            clock=clock,
        ).execute()

    return JobDefinition(
        name=RELEASE_HELD_SCOPES_JOB_NAME, handler=run, cron=RELEASE_HELD_SCOPES_CRON
    )
