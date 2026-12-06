"""Account, session and export reactions with the real producers and the real worker (story 20-7;
BRQ-10 S2, 4.2, 4.7, AC7, AC12; BRQ-01 S8; BRQ-02 A10; `notifications.md` §2, §6.2).

Every event here comes from its owner: auth's `SessionService` and session API, the users
deletion, consent and export API and jobs, and the users `AccountMergeService`. The worker is
the composition root's (`build_subscribers()`, `build_module_jobs()`); only the push vendor is
replaced by a recorder. Nothing here writes an event payload by hand.
"""

import asyncio
from collections.abc import Generator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.integrations.push import PushDeliveryReport, PushNotification
from app.core import dependencies
from app.core.database import SqlAlchemyUnitOfWork
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.jobs import defer_job_now
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationCheckOffScheduleModel,
    NotificationDeliveryModel,
    NotificationModel,
    NotificationPushTokenModel,
    NotificationSettingModel,
)
from app.modules.users.application.jobs import (
    EXPIRE_DATA_EXPORTS_JOB_NAME,
    PROCESS_ACCOUNT_DELETIONS_JOB_NAME,
)
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    open_session,
    run_db_operation,
)
from tests.outbox_harness import OutboxHarness
from tests.sms_sign_in import discard_sms, restore_sms
from tests.users.fakes import DataExportStorageFake
from tests.users.integration.test_account_ports_integration import _merge_service
from tests.users.integration.test_data_export_integration import EXPORTS
from tests.users.integration.test_data_export_integration import _change as _change_export
from tests.users.integration.test_process_account_deletions_integration import (
    _request_deletion,
    _set_due_on,
)

pytestmark = pytest.mark.integration

PUSH_TOKEN = "/v1/notifications/push-tokens/current"
SETTINGS = "/v1/notifications/settings"
UNREAD = "/v1/notifications/unread-count"
CONSENTS = "/v1/users/me/consents"


class RecordingPush:
    """The push vendor stand-in: records each per-device push and accepts it."""

    def __init__(self) -> None:
        self.sent: list[PushNotification] = []

    async def send(self, notification: PushNotification) -> PushDeliveryReport:
        self.sent.append(notification)
        return PushDeliveryReport(accepted_count=len(notification.device_tokens))

    def tokens(self) -> list[str]:
        return [token for item in self.sent for token in item.device_tokens]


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


@pytest.fixture(autouse=True)
def push(monkeypatch: pytest.MonkeyPatch) -> RecordingPush:
    recorder = RecordingPush()
    monkeypatch.setattr(dependencies, "get_push_provider", lambda: recorder)
    return recorder


# One statement, so one snapshot: a delivery job that commits its outbox rows between two
# separate counts cannot look like an idle queue.
_PENDING_WORK = """
    SELECT (SELECT count(*) FROM outbox_events WHERE dispatched_at IS NULL)
         + (SELECT count(*) FROM procrastinate_jobs WHERE status IN ('todo', 'doing'))
"""


def _run_worker(settings: Any, *, job: str | None = None) -> None:
    """The composition root's worker (dispatcher, subscribers, jobs) until nothing is left."""

    async def scenario() -> None:
        async with OutboxHarness(
            settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            if job is not None:
                await defer_job_now(harness.runtime.job_app, harness.jobs, job)

            async def idle() -> bool:
                return int(await harness.scalar(_PENDING_WORK)) == 0

            await harness.run_until(idle)
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())


def _session_id(settings: Any, access_token: str) -> UUID:
    claims = jwt.decode(access_token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    return UUID(claims["sid"])


def _register_token(client: TestClient, access_token: str, token: str) -> None:
    response = client.put(
        PUSH_TOKEN,
        json={
            "token": _device(token),
            "platform": "android",
            "language": "en",
            "permission": "granted",
        },
        headers=auth_headers(access_token),
    )
    assert response.status_code == 200, response.text


def _device(token: str) -> str:
    return f"{token}:APA91b" + "Zx9_-" * 30


def _notifications(user_id: UUID) -> list[NotificationModel]:
    async def query(session: AsyncSession) -> list[NotificationModel]:
        rows = await session.execute(
            select(NotificationModel)
            .where(NotificationModel.user_id == user_id)
            .order_by(NotificationModel.created_at)
        )
        return list(rows.scalars())

    return run_db_operation(query)


def _variants(user_id: UUID) -> list[tuple[str, str | None]]:
    return [(row.type, row.variant) for row in _notifications(user_id)]


def _token_sessions(user_id: UUID) -> set[UUID]:
    async def query(session: AsyncSession) -> set[UUID]:
        rows = await session.execute(
            select(NotificationPushTokenModel.session_id).where(
                NotificationPushTokenModel.user_id == user_id
            )
        )
        return set(rows.scalars())

    return run_db_operation(query)


def _count(model: Any, *conditions: Any) -> int:
    async def query(session: AsyncSession) -> int:
        return len(list((await session.execute(select(model).where(*conditions))).scalars()))

    return run_db_operation(query)


def _signed_in_with_device(
    client: TestClient, settings: Any, token: str
) -> tuple[AuthenticatedUser, UUID]:
    """A user whose first session's creation is already handled, with a device on it."""
    user = create_authenticated_user(client, settings)
    _run_worker(settings)
    _register_token(client, user.access_token, token)
    return user, _session_id(settings, user.access_token)


def test_a_sign_in_on_a_second_device_reaches_the_first_device_only(
    client: TestClient, integration_settings: Any, push: RecordingPush
) -> None:
    user, _ = _signed_in_with_device(client, integration_settings, "device-first")
    assert _variants(user.id) == []
    second = open_session(integration_settings, user.id)
    _register_token(client, second.access_token, "device-second")

    _run_worker(integration_settings)

    [item] = _notifications(user.id)
    assert (item.type, item.variant, item.target_type) == (
        "account_security",
        "new_sign_in",
        "settings",
    )
    assert item.params == {"platform": "ios"}
    assert item.delivery_status == "delivered"
    assert push.tokens() == [_device("device-first")]
    [sent] = push.sent
    assert sent.collapse_key == str(item.id)
    assert str(user.id) not in " ".join([*sent.payload.values(), sent.title, sent.body])
    headers = auth_headers(user.access_token)
    assert client.get(UNREAD, headers=headers).json() == {"unread_count": 1}
    read = client.post(f"/v1/notifications/{item.id}/read", headers=headers)
    assert read.json() == {"unread_count": 0}


def test_a_first_sign_in_announces_nothing(
    client: TestClient, integration_settings: Any, push: RecordingPush
) -> None:
    user = create_authenticated_user(client, integration_settings)

    _run_worker(integration_settings)

    assert _variants(user.id) == []
    assert push.sent == []


def test_a_session_ended_from_another_device_loses_its_token_and_is_announced(
    client: TestClient, integration_settings: Any, push: RecordingPush
) -> None:
    user, first_session = _signed_in_with_device(client, integration_settings, "device-first")
    second = open_session(integration_settings, user.id)
    _register_token(client, second.access_token, "device-second")
    second_session = _session_id(integration_settings, second.access_token)
    _run_worker(integration_settings)
    push.sent.clear()

    revoked = client.delete(
        f"/v1/auth/sessions/{second_session}", headers=auth_headers(user.access_token)
    )
    assert revoked.status_code == 200, revoked.text
    _run_worker(integration_settings)

    assert _token_sessions(user.id) == {first_session}
    assert _variants(user.id) == [
        ("account_security", "new_sign_in"),
        ("account_security", "signed_out_elsewhere"),
    ]
    assert push.tokens() == [_device("device-first")]

    signed_out = client.delete(
        f"/v1/auth/sessions/{first_session}", headers=auth_headers(user.access_token)
    )
    assert signed_out.status_code == 200, signed_out.text
    _run_worker(integration_settings)

    assert _token_sessions(user.id) == set()
    assert len(_notifications(user.id)) == 2


def test_a_deletion_is_confirmed_and_the_erasure_leaves_nothing_of_the_user(
    client: TestClient, integration_settings: Any, push: RecordingPush
) -> None:
    user, _ = _signed_in_with_device(client, integration_settings, "device-only")
    switched = client.patch(
        SETTINGS,
        json={"changes": [{"type": "chat_message", "enabled": False}]},
        headers=auth_headers(user.access_token),
    )
    assert switched.status_code == 200, switched.text
    exported = client.post(EXPORTS, headers=auth_headers(user.access_token))
    assert exported.status_code == 202, exported.text
    _run_worker(integration_settings)
    assert _variants(user.id) == [("data_export", "ready")]
    other = create_authenticated_user(client, integration_settings)
    for organizer in (user.id, other.id):
        _seed_check_off_schedule(organizer)

    _request_deletion(client, user.access_token)
    _run_worker(integration_settings)

    assert _variants(user.id) == [
        ("data_export", "ready"),
        ("account_security", "deletion_confirmed"),
    ]
    assert _token_sessions(user.id) == set()
    confirmed = _notifications(user.id)[-1]
    # A center item only: the request signed every device out (D-NTF-7-1).
    assert confirmed.delivery_status == "pending"
    assert [item.notification_type for item in push.sent] == ["data_export"]

    _set_due_on(user.id, date.today() - timedelta(days=1))
    _run_worker(integration_settings, job=PROCESS_ACCOUNT_DELETIONS_JOB_NAME)

    assert _notifications(user.id) == []
    assert _count(NotificationSettingModel, NotificationSettingModel.user_id == user.id) == 0
    assert (
        _count(
            NotificationCheckOffScheduleModel,
            NotificationCheckOffScheduleModel.organizer_id == user.id,
        )
        == 0
    )
    assert (
        _count(
            NotificationCheckOffScheduleModel,
            NotificationCheckOffScheduleModel.organizer_id == other.id,
        )
        == 1
    )


def test_an_export_ready_and_its_expiry_reach_the_owner_with_the_request(
    client: TestClient, integration_settings: Any, push: RecordingPush
) -> None:
    user, _ = _signed_in_with_device(client, integration_settings, "device-export")
    exported = client.post(EXPORTS, headers=auth_headers(user.access_token))
    assert exported.status_code == 202, exported.text
    export_id = UUID(exported.json()["export_id"])

    _run_worker(integration_settings)

    [ready] = _notifications(user.id)
    assert (ready.type, ready.variant, ready.target_type, ready.target_request_id) == (
        "data_export",
        "ready",
        "request",
        export_id,
    )
    assert set(ready.params) == {"link_expires_at"}
    assert push.tokens() == [_device("device-export")]

    _change_export(export_id, link_expires_at=datetime.now(UTC) - timedelta(minutes=1))
    _run_worker(integration_settings, job=EXPIRE_DATA_EXPORTS_JOB_NAME)

    expired = _notifications(user.id)[-1]
    assert (expired.variant, expired.target_request_id, expired.params) == (
        "expired",
        export_id,
        {},
    )


def test_a_c5_withdrawal_drops_the_queued_marketing_items(
    client: TestClient, integration_settings: Any
) -> None:
    user, _ = _signed_in_with_device(client, integration_settings, "device-marketing")
    headers = auth_headers(user.access_token)
    granted = client.post(
        CONSENTS,
        json={
            "consent_type": "c5",
            "granted": True,
            "method": "settings",
            "documents": [{"document_type": "consent_c5_marketing", "version": "1.0"}],
        },
        headers=headers,
    )
    assert granted.status_code == 200, granted.text
    _run_worker(integration_settings)
    held = _seed_marketing(user.id, "held")
    pending = _seed_marketing(user.id, "pending")
    delivered = _seed_marketing(user.id, "delivered")
    retry = _seed_failed_delivery(user.id, delivered)

    withdrawn = client.post(
        CONSENTS,
        json={"consent_type": "c5", "granted": False, "method": "settings", "documents": []},
        headers=headers,
    )
    assert withdrawn.status_code == 200, withdrawn.text
    _run_worker(integration_settings)

    remaining = {row.id for row in _notifications(user.id)}
    assert delivered in remaining
    assert held not in remaining and pending not in remaining
    assert _delivery_status(retry) == "abandoned"


def test_a_merge_removes_the_provisional_accounts_rows_only(
    client: TestClient, integration_settings: Any, integration_session_maker: Any
) -> None:
    provisional, provisional_session = _signed_in_with_device(
        client, integration_settings, "device-provisional"
    )
    target, _ = _signed_in_with_device(client, integration_settings, "device-target")
    for user in (provisional, target):
        switched = client.patch(
            SETTINGS,
            json={"changes": [{"type": "chat_message", "enabled": False}]},
            headers=auth_headers(user.access_token),
        )
        assert switched.status_code == 200, switched.text
        _seed_marketing(user.id, "delivered")
    assert provisional_session in _token_sessions(provisional.id)

    async def merge(redis: Redis) -> None:
        async with integration_session_maker() as session:
            await _merge_service(redis).close_provisional_account(
                session, provisional.id, target.id
            )
            await SqlAlchemyUnitOfWork(session).commit()

    asyncio.run(_with_redis(integration_settings, merge))
    _run_worker(integration_settings)

    assert _notifications(provisional.id) == []
    assert _token_sessions(provisional.id) == set()
    assert _count(NotificationSettingModel, NotificationSettingModel.user_id == provisional.id) == 0
    assert len(_notifications(target.id)) == 1
    assert len(_token_sessions(target.id)) == 1
    assert _count(NotificationSettingModel, NotificationSettingModel.user_id == target.id) == 1


async def _with_redis(settings: Any, scenario: Any) -> None:
    redis = Redis.from_url(settings.redis_url, decode_responses=False)
    try:
        await scenario(redis)
    finally:
        await redis.aclose()


def _seed_marketing(user_id: UUID, status: str) -> UUID:
    """A marketing item as the weekly run (story 20-11) leaves it (fixture data)."""
    notification_id = uuid4()

    async def command(session: AsyncSession) -> None:
        now = datetime.now(UTC)
        session.add(
            NotificationModel(
                id=notification_id,
                user_id=user_id,
                type="marketing_recommendation",
                params={"event_title": "Board games"},
                target_type="none",
                source_outbox_id=uuid4(),
                counts_in_badge=True,
                delivery_status=status,
                held_until=now + timedelta(hours=8) if status == "held" else None,
                created_at=now,
                updated_at=now,
                expires_at=now + timedelta(days=30),
            )
        )
        await session.commit()

    run_db_operation(command)
    return notification_id


def _seed_check_off_schedule(organizer_id: UUID) -> None:
    """An N15 schedule as story 20-8 will write it (fixture data)."""

    async def command(session: AsyncSession) -> None:
        now = datetime.now(UTC)
        session.add(
            NotificationCheckOffScheduleModel(
                event_id=uuid4(),
                organizer_id=organizer_id,
                fire_at=now + timedelta(days=1),
                status="scheduled",
                updated_at=now,
            )
        )
        await session.commit()

    run_db_operation(command)


def _seed_failed_delivery(user_id: UUID, notification_id: UUID) -> UUID:
    """A second device's failed try with a retry due, next to a delivered item (fixture data)."""
    delivery_id = uuid4()

    async def command(session: AsyncSession) -> None:
        token_id = (
            await session.execute(
                select(NotificationPushTokenModel.id).where(
                    NotificationPushTokenModel.user_id == user_id
                )
            )
        ).scalar_one()
        now = datetime.now(UTC)
        session.add(
            NotificationDeliveryModel(
                id=delivery_id,
                notification_id=notification_id,
                push_token_id=token_id,
                status="failed",
                attempt_count=1,
                next_attempt_at=now + timedelta(minutes=1),
                last_error_code="provider_unavailable",
                created_at=now,
            )
        )
        await session.commit()

    run_db_operation(command)
    return delivery_id


def _delivery_status(delivery_id: UUID) -> str:
    async def query(session: AsyncSession) -> str:
        return (
            await session.execute(
                select(NotificationDeliveryModel.status).where(
                    NotificationDeliveryModel.id == delivery_id
                )
            )
        ).scalar_one()

    return run_db_operation(query)
