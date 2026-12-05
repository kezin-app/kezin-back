"""Account lifecycle and retention of the requests rows over PostgreSQL (CAP-7; BRQ-02 R13, R7;
Decision Q-AUTH-1; BRQ-11 R9)."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.common.contracts import users_events
from app.common.events.envelope import EventEnvelope
from app.core import dependencies
from app.modules.requests.application.jobs import PURGE_COMPLETED_JOB_NAME
from app.modules.requests.application.subscribers import lifecycle_subscribers
from app.modules.requests.application.use_cases.purge_completed_requests import (
    PurgeCompletedRequestsUseCase,
)
from app.modules.requests.infrastructure.persistence.sqlalchemy_models import (
    RequestModel,
    RequestTimelineEntryModel,
)
from app.modules.requests.infrastructure.persistence.sqlalchemy_request_projection_repository import (  # noqa: E501
    SqlAlchemyRequestProjectionRepository,
)
from tests.integration_helpers import run_db_operation
from tests.requests.integration.support import seed_request, seed_timeline
from tests.sms_sign_in import discard_sms, restore_sms
from tests.users.fakes import DataExportStorageFake
from tests.users.integration.test_data_export_integration import _run_worker
from tests.users.integration.test_process_account_deletions_integration import (
    _deleting_user,
    _run_job,
)

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 5, 0, 0, tzinfo=UTC)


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


def _ids(*request_ids: UUID) -> set[UUID]:
    async def read(session: Any) -> set[UUID]:
        result = await session.execute(
            select(RequestModel.id).where(RequestModel.id.in_(request_ids))
        )
        return set(result.scalars())

    return run_db_operation(read)


def _timeline_count(request_id: UUID) -> int:
    async def read(session: Any) -> int:
        return int(
            await session.scalar(
                select(func.count()).where(RequestTimelineEntryModel.request_id == request_id)
            )
        )

    return run_db_operation(read)


def test_erasing_the_account_through_the_real_worker_leaves_none_of_its_rows(
    client: TestClient, integration_settings: Any
) -> None:
    user = _deleting_user(client, integration_settings)
    mine = seed_request(user.id)
    seed_timeline(mine, "pending", NOW, None)
    export = seed_request(user.id, type="export", status_detail="preparing", subject_kind="account")
    other = seed_request(uuid4())

    _run_job(integration_settings)

    assert _ids(mine, export, other) == {other}
    assert _timeline_count(mine) == 0


def test_a_merge_deletes_the_provisional_accounts_rows_only() -> None:
    provisional, kept = uuid4(), uuid4()
    gone = seed_request(provisional)
    stays = seed_request(kept)
    subscriber = next(
        s
        for s in lifecycle_subscribers(SqlAlchemyRequestProjectionRepository)
        if s.event_name == users_events.USER_MERGED
    )
    envelope = EventEnvelope(
        outbox_id=uuid4(),
        name=users_events.USER_MERGED,
        version=users_events.USER_MERGED_VERSION,
        occurred_at=NOW,
        aggregate_type="user",
        aggregate_id=provisional,
        aggregate_seq=1,
        payload={
            "user_id": str(provisional),
            "merged_into_user_id": str(kept),
            "merged_at": NOW.isoformat(),
        },
    )

    async def run(session: Any) -> None:
        await subscriber.handle(envelope, session)
        await subscriber.handle(envelope, session)
        await session.commit()

    run_db_operation(run)

    assert _ids(gone, stays) == {stays}


def test_the_purge_deletes_rows_completed_over_twelve_months_ago_in_batches() -> None:
    owner = uuid4()
    old = [
        seed_request(owner, status="cancelled", status_detail="cancelled", completed_at=at)
        for at in (NOW - timedelta(days=400), NOW - timedelta(days=366))
    ]
    seed_timeline(old[0], "cancelled", NOW - timedelta(days=400), None)
    recent = seed_request(
        owner, status="cancelled", status_detail="cancelled", completed_at=NOW - timedelta(days=300)
    )
    active = seed_request(owner)

    async def purge(session: Any) -> int:
        purged = await PurgeCompletedRequestsUseCase(
            SqlAlchemyRequestProjectionRepository(session), clock=lambda: NOW, batch=1
        ).execute()
        await session.commit()
        return purged

    assert run_db_operation(purge) >= 2
    assert _ids(*old, recent, active) == {recent, active}
    assert _timeline_count(old[0]) == 0
    assert run_db_operation(purge) == 0


def test_the_worker_runs_the_purge_job(integration_settings: Any) -> None:
    owner = uuid4()
    old = seed_request(
        owner,
        status="cancelled",
        status_detail="cancelled",
        completed_at=datetime.now(UTC) - timedelta(days=13 * 31),
    )
    recent = seed_request(
        owner,
        status="cancelled",
        status_detail="cancelled",
        completed_at=datetime.now(UTC) - timedelta(days=30),
    )

    _run_worker(integration_settings, job=PURGE_COMPLETED_JOB_NAME)

    assert _ids(old, recent) == {recent}
