"""`users.process_account_deletions` with the real worker (users story 3-8 I/O matrix; users.md
§2.1 "Erasure", §2.6, §2.7, §7; BRQ-02 S5.3, A8, A9, AC9; BR-141; retro X7).

The producer-consumer test goes through the API and the worker only: SMS sign-in, registration,
deletion request, the job, the outbox, `auth.erase_deleted_user`, then the same phone again.
Nothing here writes a `users.user.deleted` payload by hand.
"""

import asyncio
import logging
from collections.abc import Generator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.redis_store import user_version_key
from app.common.contracts.open_matters import OpenMatter
from app.common.idempotency.models import IdempotencyKeyModel
from app.core import dependencies
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.jobs import defer_job_now
from app.core.outbox.models import OutboxEventModel
from app.modules.auth.application.subscribers import ERASE_DELETED_USER_SUBSCRIBER
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import (
    AuthIdentityModel,
    AuthSessionModel,
)
from app.modules.users.application.jobs import (
    PROCESS_ACCOUNT_DELETIONS_CRON,
    PROCESS_ACCOUNT_DELETIONS_JOB_NAME,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAccountHoldModel,
    UserAcknowledgmentModel,
    UserConsentRecordModel,
    UserDeletionModel,
    UserLegalHoldModel,
    UserModel,
)
from app.modules.users.public.account_reader import UsersAccountReader
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)
from tests.outbox_harness import OutboxHarness
from tests.sms_sign_in import SIGN_IN_DEVICE, SmsSignIn, discard_sms, restore_sms
from tests.users.fakes import DataExportStorageFake, WeekdayWorkingDayCalendarReader
from tests.users.integration.test_data_export_integration import _export as _export_row
from tests.users.integration.test_data_export_integration import _names as _export_events
from tests.users.integration.test_data_export_worker_integration import _seed_ready
from tests.users.integration.test_register_user_api_integration import _body, _register

pytestmark = pytest.mark.integration

DELETION = "/v1/users/me/deletion"
JOBS_LOGGER = "app.core.jobs"
USE_CASE_LOGGER = "app.modules.users.application.use_cases.process_account_deletions"


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


@pytest.fixture(autouse=True)
def storage(monkeypatch: pytest.MonkeyPatch) -> DataExportStorageFake:
    fake = DataExportStorageFake()
    monkeypatch.setattr(dependencies, "get_worker_object_storage", lambda: fake)
    return fake


def _request_deletion(client: TestClient, access_token: str) -> None:
    response = client.post(
        DELETION,
        headers=auth_headers(access_token),
        json={"confirmed": True, "reason": "user_request"},
    )
    assert response.status_code == 202, response.text


def _deleting_user(client: TestClient, settings: Any) -> AuthenticatedUser:
    """A seeded app user with a session whose deletion request went through the API."""
    user = create_authenticated_user(client, settings)
    _request_deletion(client, user.access_token)
    return user


def _run_job(settings: Any, *, times: int = 1) -> None:
    """Queue the job and run the real worker (dispatcher, jobs and subscribers of the
    composition root) until nothing is left to do."""

    async def scenario() -> None:
        async with OutboxHarness(
            settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            for _ in range(times):
                await defer_job_now(
                    harness.runtime.job_app, harness.jobs, PROCESS_ACCOUNT_DELETIONS_JOB_NAME
                )
                await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())


def _user(user_id: UUID) -> UserModel:
    async def read(session: AsyncSession) -> UserModel:
        return (
            await session.execute(select(UserModel).where(UserModel.id == user_id))
        ).scalar_one()

    return run_db_operation(read)


def _deletion(user_id: UUID) -> UserDeletionModel:
    async def read(session: AsyncSession) -> UserDeletionModel:
        return (
            await session.execute(
                select(UserDeletionModel).where(UserDeletionModel.user_id == user_id)
            )
        ).scalar_one()

    return run_db_operation(read)


def _events(user_id: UUID, name: str) -> list[dict[str, Any]]:
    async def read(session: AsyncSession) -> list[dict[str, Any]]:
        rows = await session.execute(
            select(OutboxEventModel.payload)
            .where(OutboxEventModel.aggregate_id == user_id, OutboxEventModel.name == name)
            .order_by(OutboxEventModel.aggregate_seq)
        )
        return list(rows.scalars().all())

    return run_db_operation(read)


def _count(model: Any, *conditions: Any) -> int:
    async def read(session: AsyncSession) -> int:
        return len((await session.execute(select(model).where(*conditions))).scalars().all())

    return run_db_operation(read)


def _redis_version(settings: Any, user_id: UUID) -> int | None:
    async def read() -> int | None:
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        try:
            raw = await redis.get(user_version_key(user_id))
            return int(raw) if raw is not None else None
        finally:
            await redis.aclose()

    return asyncio.run(read())


def _set_due_on(user_id: UUID, due_on: date) -> None:
    async def command(session: AsyncSession) -> None:
        await session.execute(
            update(UserDeletionModel)
            .where(UserDeletionModel.user_id == user_id)
            .values(due_on=due_on)
        )
        await session.commit()

    run_db_operation(command)


def _seed_legal_hold(
    user_id: UUID,
    *,
    module: str,
    object_type: str,
    object_ids: list[UUID],
    released: bool = False,
) -> UUID:
    hold_id = uuid4()

    async def command(session: AsyncSession) -> None:
        now = datetime.now(UTC)
        session.add(
            UserLegalHoldModel(
                id=hold_id,
                user_id=user_id,
                reason="Synthetic hold",
                placed_by=uuid4(),
                placed_at=now - timedelta(days=1),
                released_at=now if released else None,
                released_by=uuid4() if released else None,
                scope="case evidence",
                held_module=module,
                held_object_type=object_type,
                held_object_ids=object_ids,
            )
        )
        await session.commit()

    run_db_operation(command)
    return hold_id


def _seed_idempotency_key(principal_id: UUID, scope: str) -> None:
    async def command(session: AsyncSession) -> None:
        now = datetime.now(UTC)
        session.add(
            IdempotencyKeyModel(
                scope=scope,
                principal_id=principal_id,
                key=uuid4(),
                request_hash=uuid4().hex,
                state="completed",
                response_status=201,
                response_body={"display_name": "Synthetic Person"},
                created_at=now,
                expires_at=now + timedelta(days=7),
            )
        )
        await session.commit()

    run_db_operation(command)


def _job_runs(caplog: pytest.LogCaptureFixture) -> list[dict[str, int]]:
    """The counts every run of the job logged, in order. The real worker may add a scheduled
    run (`*/15`) to the ones a test queues, so tests never count on an exact number of runs."""
    prefix = "users_account_deletions_processed "
    return [
        {
            key: int(value)
            for key, value in (
                item.split("=") for item in record.getMessage()[len(prefix) :].split()
            )
        }
        for record in caplog.records
        if record.name == USE_CASE_LOGGER and record.getMessage().startswith(prefix)
    ]


def test_an_erased_account_frees_its_phone_for_a_new_registration(
    client: TestClient, integration_settings: Any
) -> None:
    sign_in = SmsSignIn(client, integration_settings)
    registered = _register(client, _body(sign_in.registration_token()))
    assert registered.status_code == 201, registered.text
    user_id = UUID(registered.json()["user_id"])
    access_token = registered.json()["tokens"]["access_token"]

    async def fill_profile(session: AsyncSession) -> None:
        await session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(
                gender="female",
                interest_ids=[uuid4()],
                spoken_languages=["ru", "kk"],
                avatar_media_id=uuid4(),
                cover_media_id=uuid4(),
            )
        )
        session.add(
            UserAcknowledgmentModel(
                id=uuid4(),
                user_id=user_id,
                type="participant",
                documents=[{"document_type": "terms_of_service", "version": "1.0"}],
                documents_key="terms_of_service:1.0",
                accepted_at=datetime.now(UTC),
            )
        )
        await session.commit()

    run_db_operation(fill_profile)
    _request_deletion(client, access_token)
    assert _count(AuthIdentityModel, AuthIdentityModel.user_id == user_id) == 1
    assert _count(AuthSessionModel, AuthSessionModel.user_id == user_id) == 1
    consents_before = _count(UserConsentRecordModel, UserConsentRecordModel.user_id == user_id)
    assert consents_before >= 1
    before = datetime.now(UTC)

    _run_job(integration_settings)

    # Erase (users.md §2.1 "Erasure"): the personal fields are gone, the row is the tombstone.
    erased = _user(user_id)
    assert (
        erased.display_name,
        erased.date_of_birth,
        erased.gender,
        erased.city_id,
        erased.avatar_media_id,
        erased.cover_media_id,
    ) == (None, None, None, None, None, None)
    assert (erased.interest_ids, erased.spoken_languages) == ([], [])
    assert erased.status == "deleted"
    assert erased.deleted_at is not None and before <= erased.deleted_at <= datetime.now(UTC)
    # Registration 1, deletion request 2, erasure 3: written to Redis after the job's commit.
    assert erased.authorization_version == 3
    assert _redis_version(integration_settings, user_id) == 3

    deletion = _deletion(user_id)
    assert (deletion.status, deletion.completed_at, deletion.held_scopes) == (
        "completed",
        erased.deleted_at,
        None,
    )
    assert _events(user_id, "users.user.deleted") == [
        {
            "user_id": str(user_id),
            "deleted_at": erased.deleted_at.isoformat(),
            "held_scopes": [],
        }
    ]
    status_changes = _events(user_id, "users.user.status_changed")
    assert [
        (event["previous_status"], event["status"], event["cause"]) for event in status_changes
    ] == [
        ("active", "deletion_requested", "deletion_requested"),
        ("deletion_requested", "deleted", "deletion_requested"),
    ]

    # Consumer: `auth.erase_deleted_user` received the job's event and removed the access.
    assert _count(AuthIdentityModel, AuthIdentityModel.user_id == user_id) == 0
    assert _count(AuthSessionModel, AuthSessionModel.user_id == user_id) == 0

    async def inbox(session: AsyncSession) -> list[Any]:
        rows = await session.execute(
            text(
                "SELECT i.subscriber FROM event_inbox i JOIN outbox_events o "
                "ON o.outbox_id = i.outbox_id WHERE o.aggregate_id = :user_id "
                "AND o.name = 'users.user.deleted'"
            ),
            {"user_id": user_id},
        )
        return list(rows.scalars().all())

    assert sorted(run_db_operation(inbox)) == sorted(
        [
            ERASE_DELETED_USER_SUBSCRIBER,
            "blocks.remove_user_blocks",
            "chats.erase_on_user_deleted",
            "chats.close_sockets_on_user_deleted",
            "invitations.erase_on_user_deleted",
            "notifications.remove_staff_push_tokens_on_user_deleted",
            "media.erase_user_media",
            "notifications.erase_on_user_deleted",
            "plans.erase_items_on_user_deleted",
            "plans.erase_reminders_on_user_deleted",
            "requests.erase_on_user_deleted",
        ]
    )

    # Consents kept (Q-USERS-6), and so are the request and its hold.
    assert (
        _count(UserConsentRecordModel, UserConsentRecordModel.user_id == user_id) == consents_before
    )
    assert _count(UserAccountHoldModel, UserAccountHoldModel.user_id == user_id) == 1
    assert _count(UserAcknowledgmentModel, UserAcknowledgmentModel.user_id == user_id) == 1

    # Phone reuse (BRQ-02 A9): the same number verifies, is unknown, and registers again.
    sign_in._lift_resend_wait()
    requested = client.post(
        "/v1/auth/sms-code",
        headers={"X-Client-Instance": sign_in.instance},
        json={"phone": sign_in.phone},
    )
    assert requested.status_code == 202, requested.text
    verified = client.post(
        "/v1/auth/sms-code/verify",
        headers={"X-Client-Instance": sign_in.instance},
        json={
            "otp_request_id": requested.json()["otp_request_id"],
            "code": sign_in.code,
            "device": SIGN_IN_DEVICE,
        },
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["outcome"] == "registration_required"
    again = _register(client, _body(verified.json()["registration_token"]))
    assert again.status_code == 201, again.text
    new_user_id = UUID(again.json()["user_id"])
    assert new_user_id != user_id
    me = client.get("/v1/users/me", headers=auth_headers(again.json()["tokens"]["access_token"]))
    assert me.status_code == 200, me.text
    assert me.json()["user_id"] == str(new_user_id)

    # A new account without history: nothing of the erased one is attached to it.
    fresh = _user(new_user_id)
    assert (fresh.status, fresh.authorization_version, fresh.deleted_at) == ("active", 1, None)
    assert fresh.deletion_requested_at is None
    assert _count(UserAccountHoldModel, UserAccountHoldModel.user_id == new_user_id) == 0
    assert _count(UserDeletionModel, UserDeletionModel.user_id == new_user_id) == 0
    assert [
        identity.user_id
        for identity in run_db_operation(
            lambda session: _phone_identities(session, user_id, new_user_id)
        )
    ] == [new_user_id]
    assert _user(user_id).status == "deleted"

    # Tombstone (AD-4): only the erased account is reported.
    async def erased_ids(session: AsyncSession) -> frozenset[UUID]:
        return await UsersAccountReader(session).filter_erased([user_id, new_user_id])

    assert run_db_operation(erased_ids) == frozenset({user_id})


async def _phone_identities(session: AsyncSession, *user_ids: UUID) -> list[AuthIdentityModel]:
    rows = await session.execute(
        select(AuthIdentityModel).where(AuthIdentityModel.user_id.in_(user_ids))
    )
    return list(rows.scalars().all())


class OneOpenMatter:
    """Stands in for reports `OpenMattersReader`: one open case on the given user's media."""

    def __init__(self, user_id: UUID, matter: OpenMatter) -> None:
        self._user_id = user_id
        self._matter = matter

    async def get_open_matters(self, user_id: UUID) -> tuple[OpenMatter, ...]:
        return (self._matter,) if user_id == self._user_id else ()


def test_held_data_is_listed_and_leaves_the_request_partially_held(
    client: TestClient, integration_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = _deleting_user(client, integration_settings)
    message_ids = [uuid4(), uuid4()]
    chats_hold = _seed_legal_hold(
        user.id, module="chats", object_type="message", object_ids=message_ids
    )
    # Auth scope (D-E3-7) and a released hold are never listed.
    _seed_legal_hold(user.id, module="auth", object_type="session", object_ids=[uuid4()])
    _seed_legal_hold(
        user.id, module="invitations", object_type="invitation", object_ids=[], released=True
    )
    matter = OpenMatter(case_id=uuid4(), module="media", object_type="media", object_ids=())
    monkeypatch.setattr(
        dependencies, "get_worker_open_matters_reader", lambda: OneOpenMatter(user.id, matter)
    )

    _run_job(integration_settings)

    held_scopes = [
        {
            "hold_id": str(chats_hold),
            "module": "chats",
            "object_type": "message",
            "object_ids": [str(message_id) for message_id in message_ids],
        },
        {
            "hold_id": str(matter.case_id),
            "module": "media",
            "object_type": "media",
            "object_ids": [],
        },
    ]
    (event,) = _events(user.id, "users.user.deleted")
    assert event["held_scopes"] == held_scopes
    deletion = _deletion(user.id)
    assert (deletion.status, deletion.completed_at, deletion.held_scopes) == (
        "partially_held",
        None,
        held_scopes,
    )
    # The account itself is erased, and auth keeps nothing: no scope names its objects.
    erased = _user(user.id)
    assert (erased.status, erased.display_name, erased.date_of_birth) == ("deleted", None, None)
    assert erased.deleted_at is not None
    assert _count(AuthSessionModel, AuthSessionModel.user_id == user.id) == 0


def test_stored_idempotency_responses_go_with_the_erasure(
    client: TestClient, integration_settings: Any
) -> None:
    user = _deleting_user(client, integration_settings)
    other = create_authenticated_user(client, integration_settings)
    _seed_idempotency_key(user.id, "users_update_profile")
    _seed_idempotency_key(user.id, "users_record_consent")
    _seed_idempotency_key(other.id, "users_update_profile")

    _run_job(integration_settings)

    assert _count(IdempotencyKeyModel, IdempotencyKeyModel.principal_id == user.id) == 0
    assert _count(IdempotencyKeyModel, IdempotencyKeyModel.principal_id == other.id) == 1
    assert _user(other.id).status == "active"


def test_a_second_run_emits_no_second_event(
    client: TestClient, integration_settings: Any, caplog: pytest.LogCaptureFixture
) -> None:
    user = _deleting_user(client, integration_settings)

    with caplog.at_level(logging.INFO):
        _run_job(integration_settings, times=2)

    assert len(_events(user.id, "users.user.deleted")) == 1
    assert _user(user.id).authorization_version == 3
    # The worker may add a scheduled run of its own to the two queued here.
    runs = _job_runs(caplog)
    assert len(runs) >= 2
    assert sorted(run["erased"] for run in runs) == [*([0] * (len(runs) - 1)), 1]
    assert all(run["partially_held"] == run["failed"] == 0 for run in runs)
    succeeded = [
        record.getMessage()
        for record in caplog.records
        if record.name == JOBS_LOGGER
        and record.getMessage().startswith(
            f"job_succeeded job={PROCESS_ACCOUNT_DELETIONS_JOB_NAME} "
        )
    ]
    assert len(succeeded) == len(runs)


def test_a_request_close_to_its_due_date_is_reported(
    client: TestClient, integration_settings: Any, caplog: pytest.LogCaptureFixture
) -> None:
    due_soon = _deleting_user(client, integration_settings)
    due_later = _deleting_user(client, integration_settings)
    tomorrow = asyncio.run(
        WeekdayWorkingDayCalendarReader().add_working_days(datetime.now(UTC), 1)
    ).date()
    _set_due_on(due_soon.id, tomorrow)

    with caplog.at_level(logging.WARNING, logger=USE_CASE_LOGGER):
        _run_job(integration_settings)

    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.name == USE_CASE_LOGGER and record.levelno == logging.WARNING
    ]
    # Once per run that lists the request; the far request is never reported.
    assert warnings
    assert set(warnings) == {f"account_deletion_due_soon user_id={due_soon.id} due_on={tomorrow}"}
    assert _deletion(due_soon.id).status == "completed"
    assert _deletion(due_later.id).status == "completed"


def test_a_request_another_worker_holds_is_left_untouched(
    client: TestClient, integration_settings: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """The other worker has the request row locked and completes it: this job writes nothing."""
    user = _deleting_user(client, integration_settings)
    version_before = _user(user.id).authorization_version

    async def scenario() -> int:
        async with OutboxHarness(
            integration_settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            async with harness.session_maker() as other_worker:
                await other_worker.execute(
                    select(UserDeletionModel)
                    .where(UserDeletionModel.user_id == user.id)
                    .with_for_update()
                )
                await defer_job_now(
                    harness.runtime.job_app, harness.jobs, PROCESS_ACCOUNT_DELETIONS_JOB_NAME
                )
                await harness.run_until_idle()
                runs_while_locked = len(_job_runs(caplog))
                await other_worker.execute(
                    update(UserDeletionModel)
                    .where(UserDeletionModel.user_id == user.id)
                    .values(status="completed", completed_at=datetime.now(UTC))
                )
                await other_worker.commit()
            # The request is completed now: the next run does not even list it.
            await defer_job_now(
                harness.runtime.job_app, harness.jobs, PROCESS_ACCOUNT_DELETIONS_JOB_NAME
            )
            await harness.run_until_idle()
            return runs_while_locked

    with caplog.at_level(logging.INFO):
        runs_while_locked = asyncio.run(scenario())

    runs = _job_runs(caplog)
    assert runs_while_locked >= 1
    assert len(runs) > runs_while_locked
    assert all(run["erased"] == run["partially_held"] == run["failed"] == 0 for run in runs)
    assert [run["skipped"] for run in runs[:runs_while_locked]] == [1] * runs_while_locked
    assert [run["skipped"] for run in runs[runs_while_locked:]] == [0] * (
        len(runs) - runs_while_locked
    )
    untouched = _user(user.id)
    assert (untouched.status, untouched.deleted_at, untouched.authorization_version) == (
        "deletion_requested",
        None,
        version_before,
    )
    assert untouched.display_name is not None
    assert _events(user.id, "users.user.deleted") == []


def test_the_worker_schedules_the_job_every_fifteen_minutes(integration_settings: Any) -> None:
    from app.worker import build_runtime

    runtime = build_runtime(integration_settings)
    periodic = {
        periodic_task.task.name: periodic_task.cron
        for periodic_task in runtime.job_app.periodic_registry.periodic_tasks.values()
    }
    assert (
        periodic[PROCESS_ACCOUNT_DELETIONS_JOB_NAME]
        == PROCESS_ACCOUNT_DELETIONS_CRON
        == "*/15 * * * *"
    )


def test_the_erasure_expires_the_exports_and_removes_their_files(
    client: TestClient, integration_settings: Any, storage: DataExportStorageFake
) -> None:
    user = _deleting_user(client, integration_settings)
    ready = _seed_ready(user.id, storage, link_ended_for=timedelta(hours=-1))
    other = create_authenticated_user(client, integration_settings)
    other_ready = _seed_ready(other.id, storage, link_ended_for=timedelta(hours=-1))
    ready_key = f"exports/{user.id}/{ready}.json"
    other_key = f"exports/{other.id}/{other_ready}.json"
    assert ready_key in storage.objects

    _run_job(integration_settings)

    erased = _export_row(ready)
    assert (erased.status, erased.object_key) == ("expired", None)
    assert ready_key not in storage.objects
    assert _export_events(ready).count("users.export.expired") == 1
    assert _user(user.id).status == "deleted"
    kept = _export_row(other_ready)
    assert (kept.status, kept.object_key) == ("ready", other_key)
    assert other_key in storage.objects
    assert _export_events(other_ready) == []


def test_a_store_that_is_down_keeps_the_request_blocked_until_the_next_run(
    client: TestClient, integration_settings: Any, storage: DataExportStorageFake
) -> None:
    user = _deleting_user(client, integration_settings)
    ready = _seed_ready(user.id, storage, link_ended_for=timedelta(hours=-1))
    key = f"exports/{user.id}/{ready}.json"
    storage.failing_keys.add(key)

    _run_job(integration_settings)

    assert _user(user.id).status == "deletion_requested"
    assert _deletion(user.id).status == "sign_in_blocked"
    assert (_export_row(ready).status, key in storage.objects) == ("ready", True)
    assert _events(user.id, "users.user.deleted") == []

    storage.failing_keys.clear()
    _run_job(integration_settings)

    assert _user(user.id).status == "deleted"
    assert _deletion(user.id).status == "completed"
    assert (_export_row(ready).status, key in storage.objects) == ("expired", False)
    assert _export_events(ready).count("users.export.expired") == 1
