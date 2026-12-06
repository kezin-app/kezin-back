"""`PUT/DELETE /v1/admin/notifications/push-tokens/current`, the staff web-push job and the
`auth.session.revoked` reaction through the real app, the migrated tables, the real audits
service and the real worker (story 20-14; notifications.admin.yaml; BRQ-13 A2, AC3, R7, R11;
Decision D-35)."""

import asyncio
import hashlib
from collections.abc import Generator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import select, update

from app.common.integrations.push import PushDeliveryReport, PushNotification
from app.core.dependencies import (
    build_event_registry,
    build_notification_deps,
    get_staff_alert_service,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.notifications.application.jobs import build_notification_jobs
from app.modules.notifications.application.subscribers import build_notification_subscribers
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationStaffPushTokenModel,
)
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

PATH = "/v1/admin/notifications/push-tokens/current"
SIGN_OUT = "/v1/admin/auth/sign-out"
REFRESH = "/v1/admin/auth/refresh"
COOKIE = "kezin_staff_refresh"


@pytest.fixture
def client(integration_client: TestClient) -> Generator[TestClient]:
    yield integration_client


def _token() -> str:
    return f"fcm-web-{uuid4().hex}{uuid4().hex}"


class Signed:
    def __init__(self, client: TestClient, member: Staff, language: str = "en") -> None:
        response = member.sign_in(client)
        assert response.status_code == 200, response.text
        self.client = client
        self.member = member
        self.headers = {
            **auth_headers(response.json()["access_token"]),
            "Accept-Language": language,
        }
        cookie: SimpleCookie = SimpleCookie()
        cookie.load(response.headers["set-cookie"])
        self.refresh_token = cookie[COOKIE].value
        self.session_id: UUID = member.sessions()[-1].id

    def register(self, token: str, language: str | None = None):  # type: ignore[no-untyped-def]
        headers = {**self.headers, **({"Accept-Language": language} if language else {})}
        return self.client.put(PATH, headers=headers, json={"token": token})

    def delete(self):  # type: ignore[no-untyped-def]
        return self.client.delete(PATH, headers=self.headers)

    def sign_out(self):  # type: ignore[no-untyped-def]
        return self.client.post(SIGN_OUT, headers=self.headers)

    def refresh(self):  # type: ignore[no-untyped-def]
        return self.client.post(REFRESH, headers={"Cookie": f"{COOKIE}={self.refresh_token}"})


def _rows(**where: Any) -> list[NotificationStaffPushTokenModel]:
    async def read(session: Any) -> list[NotificationStaffPushTokenModel]:
        statement = select(NotificationStaffPushTokenModel)
        for column, value in where.items():
            statement = statement.where(getattr(NotificationStaffPushTokenModel, column) == value)
        return list((await session.execute(statement)).scalars())

    return run_db_operation(read)


def _audit(object_id: UUID) -> list[AuditActionEntryModel]:
    async def read(session: Any) -> list[AuditActionEntryModel]:
        statement = select(AuditActionEntryModel).where(
            AuditActionEntryModel.object_id == object_id
        )
        return list((await session.execute(statement)).scalars())

    return run_db_operation(read)


def _expire_activity(settings: Any, session_id: UUID) -> None:
    async def run() -> None:
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        try:
            await redis.delete(f"auth:staff_activity:{session_id}")
        finally:
            await redis.aclose()

    asyncio.run(run())


class RecordingPush:
    def __init__(self) -> None:
        self.sent: list[PushNotification] = []
        self.rejected: set[str] = set()

    async def send(self, notification: PushNotification) -> PushDeliveryReport:
        self.sent.append(notification)
        [token] = notification.device_tokens
        if token in self.rejected:
            return PushDeliveryReport(accepted_count=0, rejected_tokens=(token,))
        return PushDeliveryReport(accepted_count=1)


def _deliver(settings: Any, push: RecordingPush | None = None) -> None:
    deps = replace(build_notification_deps(build_event_registry()), push=push or RecordingPush())

    async def run() -> None:
        async with OutboxHarness(
            settings,
            events=build_event_registry(),
            subscribers=build_notification_subscribers(deps),
            jobs=build_notification_jobs(deps),
        ) as harness:
            await harness.run_until_idle()

    asyncio.run(run())


def _raise_deadline_alert(case_id: UUID, roles: tuple[str, ...] = ("moderator",)) -> None:
    async def operation(session: Any) -> None:
        await get_staff_alert_service().send(
            session,
            "case_deadline_80",
            roles,
            "case",
            case_id,
            {"case_number": "2026-014", "due_at": datetime(2026, 12, 9, 9, 0, tzinfo=UTC)},
        )
        await session.commit()

    run_db_operation(operation)


# --- API -----------------------------------------------------------------------------------


def test_register_stores_the_token_encrypted_bound_to_the_session_and_audits_it(
    client: TestClient,
) -> None:
    signed = Signed(client, Staff("moderator"), "kk")
    token = _token()

    response = signed.register(token)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminStaffPushTokenResponse")
    assert set(body) == {"language", "updated_at"} and body["language"] == "kk"
    assert token not in response.text
    [row] = _rows(session_id=signed.session_id)
    assert row.user_id == signed.member.user_id and row.language == "kk"
    assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token.encode() not in bytes(row.token_ciphertext)
    [entry] = _audit(row.id)
    assert entry.action == "notifications.staff_push_token.register"
    assert token not in repr(entry.__dict__)


def test_registering_again_updates_the_one_row_of_the_session(client: TestClient) -> None:
    signed = Signed(client, Staff("support"))
    signed.register(_token(), "ru")
    [first] = _rows(session_id=signed.session_id)

    assert signed.register(_token(), "en").status_code == 200

    [second] = _rows(session_id=signed.session_id)
    assert second.id == first.id and second.language == "en"
    assert second.updated_at >= first.updated_at


def test_a_token_moves_to_the_staff_member_who_registers_it_last(client: TestClient) -> None:
    first, second = Signed(client, Staff("admin")), Signed(client, Staff("moderator"))
    token = _token()
    assert first.register(token).status_code == 200

    assert second.register(token).status_code == 200

    [row] = _rows(token_hash=hashlib.sha256(token.encode()).hexdigest())
    assert row.user_id == second.member.user_id and row.session_id == second.session_id
    assert _rows(session_id=first.session_id) == []


@pytest.mark.parametrize("token", ["short", "a" * 5000, "has space in it 0123456789", ""])
def test_a_malformed_token_is_rejected_and_not_stored(client: TestClient, token: str) -> None:
    signed = Signed(client, Staff())

    response = signed.register(token)

    assert response.status_code == 422
    assert "input" not in response.text
    assert _rows(session_id=signed.session_id) == []


def test_a_token_with_a_forbidden_character_is_push_token_invalid(client: TestClient) -> None:
    signed = Signed(client, Staff())

    response = signed.register("token/with/slashes/0123456789")

    assert_error_response(response, status=422, error_code="PUSH_TOKEN_INVALID")
    assert "slashes" not in response.text


def test_delete_removes_the_token_audits_it_and_is_idempotent(client: TestClient) -> None:
    signed = Signed(client, Staff("moderator"))
    signed.register(_token())
    [row] = _rows(session_id=signed.session_id)

    first, second = signed.delete(), signed.delete()

    assert first.status_code == 200 and second.status_code == 200
    assert_matches_contract_schema(first.json(), "SuccessResponse")
    assert _rows(session_id=signed.session_id) == []
    assert sorted(e.action for e in _audit(row.id)) == [
        "notifications.staff_push_token.delete",
        "notifications.staff_push_token.register",
    ]


def test_the_operations_need_a_staff_token(client: TestClient, integration_settings: Any) -> None:
    app_user = create_authenticated_user(client, integration_settings)
    body = {"token": _token()}

    assert client.put(PATH, json=body).status_code == 401
    assert client.delete(PATH).status_code == 401
    assert (
        client.put(PATH, headers=auth_headers(app_user.access_token), json=body).status_code == 403
    )


# --- producer-consumer: auth.session.revoked --------------------------------------------------


def test_signing_out_deletes_the_token(client: TestClient, integration_settings: Any) -> None:
    signed = Signed(client, Staff("moderator"))
    other = Signed(client, Staff("moderator"))
    signed.register(_token())
    other.register(_token())

    assert signed.sign_out().status_code == 200
    _deliver(integration_settings)

    assert _rows(session_id=signed.session_id) == []
    assert len(_rows(session_id=other.session_id)) == 1


def test_an_idle_timeout_keeps_the_token(client: TestClient, integration_settings: Any) -> None:
    signed = Signed(client, Staff("moderator"))
    signed.register(_token())
    _expire_activity(integration_settings, signed.session_id)

    response = signed.refresh()
    assert_error_response(response, status=401, error_code="SESSION_IDLE_EXPIRED")
    [revoked] = signed.member.events("auth.session.revoked")
    assert revoked["reason"] == "idle_timeout"
    _deliver(integration_settings)

    assert len(_rows(session_id=signed.session_id)) == 1


def test_signing_in_again_moves_the_kept_token_to_the_new_session(
    client: TestClient, integration_settings: Any
) -> None:
    member = Staff("moderator")
    first = Signed(client, member)
    token = _token()
    first.register(token)
    _expire_activity(integration_settings, first.session_id)
    first.refresh()
    _deliver(integration_settings)

    second = Signed(client, member)
    assert second.register(token).status_code == 200
    _deliver(integration_settings)

    [row] = _rows(user_id=member.user_id)
    assert row.session_id == second.session_id


# --- web push job ----------------------------------------------------------------------------


def test_a_case_deadline_alert_pushes_to_the_tokens_of_its_roles_in_their_language(
    client: TestClient, integration_settings: Any
) -> None:
    moderator = Signed(client, Staff("moderator"), "en")
    other_moderator = Signed(client, Staff("moderator"), "kk")
    support = Signed(client, Staff("support"), "en")
    mine, theirs, not_mine = _token(), _token(), _token()
    moderator.register(mine)
    other_moderator.register(theirs)
    support.register(not_mine)
    case_id, push = uuid4(), RecordingPush()

    _raise_deadline_alert(case_id)
    _deliver(integration_settings, push)

    ours = {
        n.device_tokens[0]: n for n in push.sent if n.device_tokens[0] in {mine, theirs, not_mine}
    }
    assert set(ours) == {mine, theirs}
    english = ours[mine]
    assert english.title == "" and english.body == ""
    assert set(english.payload) == {"title", "alert_id", "object_type", "object_id"}
    assert english.payload["title"] == "Case deadline approaching"
    assert english.payload["object_type"] == "case" and english.payload["object_id"] == str(case_id)
    assert ours[theirs].payload["title"] != english.payload["title"]
    assert "2026-014" not in repr(english.payload)


def test_a_rejected_web_push_token_is_deleted(
    client: TestClient, integration_settings: Any
) -> None:
    signed = Signed(client, Staff("moderator"))
    token = _token()
    signed.register(token)
    push = RecordingPush()
    push.rejected.add(token)

    _raise_deadline_alert(uuid4())
    _deliver(integration_settings, push)

    assert _rows(session_id=signed.session_id) == []


def test_other_alert_types_are_not_pushed(client: TestClient, integration_settings: Any) -> None:
    signed = Signed(client, Staff("moderator"))
    token = _token()
    signed.register(token)
    push = RecordingPush()

    async def operation(session: Any) -> None:
        await get_staff_alert_service().send(
            session, "case_overdue", ("moderator",), "case", uuid4(), {"case_number": "7"}
        )
        await session.commit()

    run_db_operation(operation)
    _deliver(integration_settings, push)

    assert token not in {n.device_tokens[0] for n in push.sent}


# --- purge ------------------------------------------------------------------------------------


def test_the_purge_job_deletes_tokens_not_registered_for_thirty_days(
    client: TestClient, integration_settings: Any
) -> None:
    stale, fresh = Signed(client, Staff()), Signed(client, Staff())
    stale.register(_token())
    fresh.register(_token())

    async def age(session: Any) -> None:
        await session.execute(
            update(NotificationStaffPushTokenModel)
            .where(NotificationStaffPushTokenModel.session_id == stale.session_id)
            .values(updated_at=datetime.now(UTC) - timedelta(days=31))
        )
        await session.commit()

    run_db_operation(age)
    deps = build_notification_deps(build_event_registry())
    job = next(
        job
        for job in build_notification_jobs(deps)
        if job.name == "notifications.purge_stale_staff_push_tokens"
    )

    async def run(session: Any) -> None:
        await job.handler(session, {})
        await session.commit()

    run_db_operation(run)

    assert _rows(session_id=stale.session_id) == []
    assert len(_rows(session_id=fresh.session_id)) == 1
