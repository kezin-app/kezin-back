"""`GET /v1/users/me/deletion-preview` and `POST /v1/users/me/deletion` against the stack
(users story 3-7 I/O matrix; BRQ-02 S5.1-S5.2, A2, A7, R7, AC8; BRQ-01 4.6; BR-141; D-E2-R1;
Q-USERS-5, Q-USERS-9)."""

import asyncio
from collections.abc import Generator, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.authorization.redis_store import user_version_key
from app.common.contracts.event_membership import (
    EventParticipationCounts,
    UserActiveParticipationCounts,
)
from app.common.events.envelope import DomainEvent
from app.common.exceptions.base import DependencyUnavailableError
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_event_membership_reader,
    get_event_outbox,
    get_event_reader,
)
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import (
    AppWorkingCalendarModel,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyWorkingCalendarRepository,
)
from app.modules.app_configs.public.working_day_calendar_reader import (
    AppConfigsWorkingDayCalendarReader,
)
from app.modules.users.application.dto import RequestAccountDeletionCommand
from app.modules.users.application.use_cases.request_account_deletion import (
    RequestAccountDeletionUseCase,
)
from app.modules.users.domain.enums import DeletionReason, UserStatus
from app.modules.users.domain.exceptions import DeletionAlreadyRequestedError
from app.modules.users.infrastructure.integrations.empty_event_membership_reader import (
    EmptyEventMembershipReader,
)
from app.modules.users.infrastructure.integrations.empty_event_reader import EmptyEventReader
from app.modules.users.infrastructure.integrations.empty_media_reader import EmptyMediaReader
from app.modules.users.infrastructure.persistence.sqlalchemy_account_deletion_repository import (
    SqlAlchemyAccountDeletionRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_account_hold_repository import (
    SqlAlchemyAccountHoldRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_consent_repository import (
    SqlAlchemyConsentRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAccountHoldModel,
    UserConsentRecordModel,
    UserDeletionModel,
    UserModel,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_people_repository import (
    SqlAlchemyPeopleRepository,
)
from app.modules.users.public.person_reader import UsersPersonReader
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    count_active_sessions,
    create_authenticated_user,
    open_session,
    run_db_operation,
)
from tests.sms_sign_in import SIGN_IN_DEVICE, SmsSignIn, discard_sms, restore_sms
from tests.users.fakes import WeekdayWorkingDayCalendarReader
from tests.users.integration.test_account_holds_integration import Stack
from tests.users.integration.test_account_holds_integration import _run as run_with_stack
from tests.users.integration.test_register_user_api_integration import _body, _register

pytestmark = pytest.mark.integration

ALMATY = ZoneInfo("Asia/Almaty")
PREVIEW = "/v1/users/me/deletion-preview"
DELETION = "/v1/users/me/deletion"
USER_REQUEST = {"confirmed": True, "reason": "user_request"}
CONSENT_WITHDRAWN = {"confirmed": True, "reason": "consent_withdrawn"}


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    for dependency in (get_event_reader, get_event_membership_reader, get_event_outbox):
        integration_client.app.dependency_overrides.pop(dependency, None)
    restore_sms(integration_client.app)


def _headers(access_token: str, language: str = "en") -> dict[str, str]:
    return {**auth_headers(access_token), "Accept-Language": language}


def _preview(client: TestClient, access_token: str) -> httpx.Response:
    return client.get(PREVIEW, headers=_headers(access_token))


def _delete(client: TestClient, access_token: str, body: Any = USER_REQUEST) -> httpx.Response:
    return client.post(DELETION, headers=_headers(access_token), json=body)


def _weekdays_after(start: date, end: date) -> int:
    """Monday-Friday days in `(start, end]`, counted without the adapter under test."""
    return sum(
        1
        for offset in range(1, (end - start).days + 1)
        if (start + timedelta(days=offset)).weekday() < 5
    )


def _state(user_id: UUID) -> dict[str, Any]:
    async def read(session: AsyncSession) -> dict[str, Any]:
        user = (
            await session.execute(
                select(
                    UserModel.status,
                    UserModel.authorization_version,
                    UserModel.deletion_requested_at,
                    UserModel.deletion_due_on,
                ).where(UserModel.id == user_id)
            )
        ).one()
        deletions = (
            (
                await session.execute(
                    select(UserDeletionModel).where(UserDeletionModel.user_id == user_id)
                )
            )
            .scalars()
            .all()
        )
        holds = (
            (
                await session.execute(
                    select(UserAccountHoldModel)
                    .where(UserAccountHoldModel.user_id == user_id)
                    .order_by(UserAccountHoldModel.created_at)
                )
            )
            .scalars()
            .all()
        )
        consents = (
            (
                await session.execute(
                    select(UserConsentRecordModel)
                    .where(UserConsentRecordModel.user_id == user_id)
                    .order_by(UserConsentRecordModel.recorded_at)
                )
            )
            .scalars()
            .all()
        )
        events = (
            await session.execute(
                select(OutboxEventModel.name, OutboxEventModel.payload)
                .where(
                    OutboxEventModel.name.like("users.%"),
                    OutboxEventModel.name != "users.user.registered",
                    OutboxEventModel.payload["user_id"].astext == str(user_id),
                    OutboxEventModel.payload["method"].astext.is_distinct_from("registration"),
                )
                .order_by(OutboxEventModel.occurred_at, OutboxEventModel.aggregate_seq)
            )
        ).all()
        return {
            "status": user.status,
            "version": user.authorization_version,
            "deletion_requested_at": user.deletion_requested_at,
            "deletion_due_on": user.deletion_due_on,
            "deletions": list(deletions),
            "holds": list(holds),
            "consents": list(consents),
            "events": [(event.name, event.payload) for event in events],
        }

    return run_db_operation(read)


def _event_names(state: Mapping[str, Any]) -> list[str]:
    return [name for name, _payload in state["events"]]


def _redis_version(settings: Any, user_id: UUID) -> int | None:
    async def read() -> int | None:
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        try:
            raw = await redis.get(user_version_key(user_id))
            return int(raw) if raw is not None else None
        finally:
            await redis.aclose()

    return asyncio.run(read())


def _warmed_redis_version(client: TestClient, settings: Any, user: AuthenticatedUser) -> int:
    """The Redis authorization version once request validation has synced it from the database."""
    assert _preview(client, user.access_token).status_code == 200
    version = _redis_version(settings, user.id)
    assert version == 1
    return version


def _seed_hold(user_id: UUID, kind: str, *, ends_at: datetime | None = None) -> None:
    """The hold behind a seeded restricted status, so the recompute sees it (fixture data)."""

    async def command(session: AsyncSession) -> None:
        now = datetime.now(UTC)
        session.add(
            UserAccountHoldModel(
                hold_id=uuid4(),
                user_id=user_id,
                kind=kind,
                ends_at=ends_at,
                source="reports_action",
                source_ref=uuid4(),
                reason_code="P3",
                starts_at=now,
                created_at=now,
            )
        )
        await session.commit()

    run_db_operation(command)


def _banned_user(client: TestClient, settings: Any) -> AuthenticatedUser:
    user = create_authenticated_user(client, settings, status=UserStatus.BANNED)
    _seed_hold(user.id, "ban")
    return user


class EventsWithUpcoming(EmptyEventReader):
    def __init__(self, *event_ids: UUID) -> None:
        self.event_ids = event_ids

    async def list_upcoming_event_ids_by_organizer(self, organizer_id: UUID) -> Sequence[UUID]:
        return self.event_ids


class UnavailableEvents(EmptyEventReader):
    async def list_upcoming_event_ids_by_organizer(self, organizer_id: UUID) -> Sequence[UUID]:
        raise DependencyUnavailableError("events")


class MembershipsWithCounts(EmptyEventMembershipReader):
    def __init__(self, going: Mapping[UUID, int], own: UserActiveParticipationCounts) -> None:
        self.going = going
        self.own = own

    async def get_counts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventParticipationCounts]:
        return {
            event_id: EventParticipationCounts(
                event_id=event_id,
                going_count=self.going[event_id],
                seats_left=0,
                confirmed_count=0,
                unconfirmed_count=0,
                pending_count=0,
                waitlist_count=0,
            )
            for event_id in event_ids
        }

    async def count_user_active(self, user_id: UUID) -> UserActiveParticipationCounts:
        return self.own


class UnavailableCounts(EmptyEventMembershipReader):
    async def get_counts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventParticipationCounts]:
        raise DependencyUnavailableError("participations")


class UnavailableMemberships(EmptyEventMembershipReader):
    async def count_user_active(self, user_id: UUID) -> UserActiveParticipationCounts:
        raise DependencyUnavailableError("participations")


# --- preview -----------------------------------------------------------------------------------


def test_the_preview_of_an_active_user_is_all_zeros(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)

    response = _preview(client, user.access_token)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "UserDeletionPreviewResponse")
    assert body == {
        "future_organized_events": 0,
        "notified_participants": 0,
        "active_joins": 0,
        "waitlist_entries": 0,
        "erasure_working_days": 15,
    }
    assert _state(user.id)["status"] == "active"


def test_the_preview_counts_what_the_ports_report(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    first, second = uuid4(), uuid4()
    client.app.dependency_overrides[get_event_reader] = lambda: EventsWithUpcoming(first, second)
    client.app.dependency_overrides[get_event_membership_reader] = lambda: MembershipsWithCounts(
        {first: 4, second: 6},
        UserActiveParticipationCounts(going_count=2, waitlist_count=3, pending_count=1),
    )

    response = _preview(client, user.access_token)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "UserDeletionPreviewResponse")
    assert body == {
        "future_organized_events": 2,
        "notified_participants": 10,
        "active_joins": 3,
        "waitlist_entries": 3,
        "erasure_working_days": 15,
    }


@pytest.mark.parametrize(
    ("dependency", "adapter"),
    [
        (get_event_reader, UnavailableEvents),
        (get_event_membership_reader, UnavailableMemberships),
    ],
)
def test_the_preview_fails_closed_when_a_port_is_down(
    client: TestClient, integration_settings: Any, dependency: Any, adapter: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    client.app.dependency_overrides[dependency] = adapter

    response = _preview(client, user.access_token)

    assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")


def test_the_preview_fails_closed_when_the_event_counts_are_down(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    client.app.dependency_overrides[get_event_reader] = lambda: EventsWithUpcoming(uuid4())
    client.app.dependency_overrides[get_event_membership_reader] = UnavailableCounts

    response = _preview(client, user.access_token)

    assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")


def test_the_preview_needs_a_session(client: TestClient) -> None:
    assert client.get(PREVIEW).status_code == 401
    assert client.post(DELETION, json=USER_REQUEST).status_code == 401


# --- request -----------------------------------------------------------------------------------


def test_a_request_blocks_sign_in_on_every_device_at_once(
    client: TestClient, integration_settings: Any
) -> None:
    sign_in = SmsSignIn(client, integration_settings)
    registered = _register(client, _body(sign_in.registration_token()))
    assert registered.status_code == 201, registered.text
    user_id = UUID(registered.json()["user_id"])
    access_token = registered.json()["tokens"]["access_token"]
    other_device = open_session(integration_settings, user_id)
    assert count_active_sessions(client, user_id) == 2
    before = datetime.now(UTC)

    response = _delete(client, access_token)

    assert response.status_code == 202, response.text
    body = response.json()
    assert_matches_contract_schema(body, "UserDeletionResponse")
    assert set(body) == {"status", "requested_at", "deletion_due_on"}
    assert body["status"] == "deletion_requested"
    requested_at = datetime.fromisoformat(body["requested_at"])
    due_on = date.fromisoformat(body["deletion_due_on"])
    assert before <= requested_at <= datetime.now(UTC)
    assert due_on.weekday() < 5
    assert _weekdays_after(requested_at.astimezone(ALMATY).date(), due_on) == 15

    state = _state(user_id)
    assert (state["status"], state["version"]) == ("deletion_requested", 2)
    assert (state["deletion_requested_at"], state["deletion_due_on"]) == (requested_at, due_on)
    (deletion,) = state["deletions"]
    assert (deletion.source, deletion.reason, deletion.status) == (
        "user",
        "user_request",
        "sign_in_blocked",
    )
    assert (deletion.requested_at, deletion.verified_at, deletion.sign_in_blocked_at) == (
        requested_at,
        requested_at,
        requested_at,
    )
    assert (deletion.due_on, deletion.completed_at, deletion.actor_id) == (due_on, None, None)
    (hold,) = state["holds"]
    assert (hold.kind, hold.source, hold.source_ref, hold.released_at, hold.ends_at) == (
        "deletion",
        "user",
        deletion.id,
        None,
        None,
    )
    assert [record.method for record in state["consents"]] == ["registration"]
    assert _event_names(state) == ["users.user.deletion_requested", "users.user.status_changed"]
    assert state["events"][0][1] == {
        "user_id": str(user_id),
        "requested_at": requested_at.isoformat(),
        "scheduled_for": due_on.isoformat(),
        "reason": "user",
    }
    assert state["events"][1][1]["cause"] == "deletion_requested"
    assert count_active_sessions(client, user_id) == 0
    assert _redis_version(integration_settings, user_id) == 2

    # The other device (I/O matrix "Other device").
    refresh = client.post("/v1/auth/refresh", json={"refresh_token": other_device.refresh_token})
    assert_error_response(refresh, status=401, error_code="SESSION_REVOKED")
    assert_error_response(
        _preview(client, other_device.access_token), status=401, error_code="SESSION_REVOKED"
    )
    # The requesting device is signed out too, and a repeated request has no session to use.
    assert_error_response(_delete(client, access_token), status=401, error_code="SESSION_REVOKED")
    assert len(_state(user_id)["deletions"]) == 1

    # A new sign-in with the same number is refused (BRQ-02 AC8).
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
    pending = assert_error_response(verified, status=403, error_code="ACCOUNT_DELETION_PENDING")
    assert pending["details"]["deletion_due_on"] == due_on.isoformat()
    assert count_active_sessions(client, user_id) == 0


def test_a_banned_user_deletes_the_account_from_the_restricted_session(
    client: TestClient, integration_settings: Any
) -> None:
    user = _banned_user(client, integration_settings)
    assert_error_response(
        client.get("/v1/users/me/settings", headers=_headers(user.access_token)),
        status=403,
        error_code="ACCOUNT_BANNED",
    )

    preview = _preview(client, user.access_token)
    response = _delete(client, user.access_token)

    assert preview.status_code == 200, preview.text
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "deletion_requested"
    state = _state(user.id)
    assert state["status"] == "deletion_requested"
    assert [(hold.kind, hold.released_at) for hold in state["holds"]] == [
        ("ban", None),
        ("deletion", None),
    ]
    assert _event_names(state) == ["users.user.deletion_requested", "users.user.status_changed"]
    status_changed = state["events"][1][1]
    assert (status_changed["previous_status"], status_changed["status"]) == (
        "banned",
        "deletion_requested",
    )
    assert count_active_sessions(client, user.id) == 0
    refresh = client.post("/v1/auth/refresh", json={"refresh_token": user.refresh_token})
    assert_error_response(refresh, status=401, error_code="SESSION_REVOKED")


def test_a_suspended_user_deletes_the_account_from_the_restricted_session(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings, status=UserStatus.SUSPENDED)
    _seed_hold(user.id, "suspension", ends_at=datetime.now(UTC) + timedelta(days=7))

    response = _delete(client, user.access_token)

    assert response.status_code == 202, response.text
    assert response.json()["status"] == "deletion_requested"
    state = _state(user.id)
    assert state["status"] == "deletion_requested"
    assert [(hold.kind, hold.released_at) for hold in state["holds"]] == [
        ("suspension", None),
        ("deletion", None),
    ]
    assert _event_names(state) == ["users.user.deletion_requested", "users.user.status_changed"]
    assert state["events"][1][1]["previous_status"] == "suspended"
    assert count_active_sessions(client, user.id) == 0


def test_a_c1_withdrawal_is_a_deletion_with_a_consent_record(
    client: TestClient, integration_settings: Any
) -> None:
    registered = _register(
        client, _body(SmsSignIn(client, integration_settings).registration_token())
    )
    assert registered.status_code == 201, registered.text
    user_id = UUID(registered.json()["user_id"])

    response = _delete(client, registered.json()["tokens"]["access_token"], CONSENT_WITHDRAWN)

    assert response.status_code == 202, response.text
    assert_matches_contract_schema(response.json(), "UserDeletionResponse")
    requested_at = datetime.fromisoformat(response.json()["requested_at"])
    state = _state(user_id)
    assert state["status"] == "deletion_requested"
    (deletion,) = state["deletions"]
    assert (deletion.source, deletion.reason) == ("user", "consent_withdrawn")
    (hold,) = state["holds"]
    assert (hold.kind, hold.source, hold.source_ref) == ("deletion", "c1_withdrawal", deletion.id)
    registration, withdrawal = state["consents"]
    assert (registration.consent_type, registration.granted) == ("c1", True)
    assert (
        withdrawal.consent_type,
        withdrawal.granted,
        withdrawal.documents,
        withdrawal.method,
        withdrawal.recorded_at,
    ) == ("c1", False, [], "deletion", requested_at)
    assert _event_names(state) == [
        "users.consent.changed",
        "users.user.deletion_requested",
        "users.user.status_changed",
    ]
    assert state["events"][0][1] == {
        "user_id": str(user_id),
        "consent_type": "c1",
        "granted": False,
        "documents": [],
        "method": "deletion",
        "at": requested_at.isoformat(),
    }
    assert state["events"][1][1]["reason"] == "user"
    assert count_active_sessions(client, user_id) == 0


def test_others_see_a_deleted_user_right_after_the_request(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    viewer = create_authenticated_user(client, integration_settings)
    assert (
        client.get(f"/v1/users/{user.id}", headers=_headers(viewer.access_token)).status_code == 200
    )

    assert _delete(client, user.access_token).status_code == 202

    response = client.get(f"/v1/users/{user.id}", headers=_headers(viewer.access_token))
    body = assert_error_response(response, status=410, error_code="USER_DELETED")
    assert body["message"] == "Deleted user"
    assert "Seed User" not in response.text

    async def read(session: AsyncSession) -> Any:
        reader = UsersPersonReader(SqlAlchemyPeopleRepository(session), EmptyMediaReader())
        return await reader.get_person_refs([user.id])

    assert run_db_operation(read)[user.id].is_deleted is True


@pytest.mark.parametrize(
    "body",
    [
        {"confirmed": False, "reason": "user_request"},
        {"reason": "user_request"},
        {"confirmed": True},
        {"confirmed": True, "reason": "under_age"},
        {"confirmed": True, "reason": "data_subject_request"},
        {"confirmed": True, "reason": "user_request", "undo": True},
        {"confirmed": "yes", "reason": "user_request"},
        {"confirmed": 1, "reason": "user_request"},
        {"confirmed": 1.0, "reason": "user_request"},
        {"confirmed": "true", "reason": "user_request"},
    ],
)
def test_an_unconfirmed_or_malformed_request_changes_nothing(
    client: TestClient, integration_settings: Any, body: dict[str, Any]
) -> None:
    user = create_authenticated_user(client, integration_settings)

    response = _delete(client, user.access_token, body)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    state = _state(user.id)
    assert (state["status"], state["deletions"], state["holds"]) == ("active", [], [])
    assert count_active_sessions(client, user.id) == 1
    assert _preview(client, user.access_token).status_code == 200


def test_an_open_deletion_request_answers_already_requested(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)

    async def seed(session: AsyncSession) -> None:
        session.add(
            UserDeletionModel(
                user_id=user.id,
                source="staff",
                reason="data_subject_request",
                requested_at=datetime.now(UTC),
                due_on=date(2026, 12, 31),
                status="requested",
            )
        )
        await session.commit()

    run_db_operation(seed)
    version_before = _warmed_redis_version(client, integration_settings, user)

    response = _delete(client, user.access_token)

    body = assert_error_response(response, status=409, error_code="DELETION_ALREADY_REQUESTED")
    assert body["message"] == "Account deletion has already been requested"
    state = _state(user.id)
    assert body["details"]["type"] == "alert"
    assert (state["status"], state["holds"], state["events"]) == ("active", [], [])
    assert [deletion.status for deletion in state["deletions"]] == ["requested"]
    assert count_active_sessions(client, user.id) == 1
    assert _redis_version(integration_settings, user.id) == version_before


@pytest.mark.parametrize(
    ("language", "message"),
    [
        ("ru", "Удаление аккаунта уже запрошено"),
        ("kk", "Аккаунтты жою туралы өтініш бұрын жіберілген"),
    ],
)
def test_already_requested_is_localized(
    client: TestClient, integration_settings: Any, language: str, message: str
) -> None:
    user = create_authenticated_user(client, integration_settings)

    async def seed(session: AsyncSession) -> None:
        session.add(
            UserDeletionModel(
                user_id=user.id,
                source="staff",
                reason="data_subject_request",
                requested_at=datetime.now(UTC),
                due_on=date(2026, 12, 31),
                status="partially_held",
            )
        )
        await session.commit()

    run_db_operation(seed)

    response = client.post(
        DELETION, headers=_headers(user.access_token, language), json=USER_REQUEST
    )

    body = assert_error_response(response, status=409, error_code="DELETION_ALREADY_REQUESTED")
    assert body["message"] == message


def test_two_concurrent_requests_end_in_one_deletion(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)
    open_session(integration_settings, user.id)

    async def request(stack: Stack, reason: DeletionReason) -> Any:
        async with integration_session_maker() as session:
            use_case = RequestAccountDeletionUseCase(
                SqlAlchemyAccountHoldRepository(session),
                SqlAlchemyAccountDeletionRepository(session),
                SqlAlchemyConsentRepository(session),
                WeekdayWorkingDayCalendarReader(),
                OutboxStore(session, stack.events),
                stack.sessions,
                stack.access_state,
                session,
                SqlAlchemyUnitOfWork(session),
            )
            return await use_case.execute(user.id, RequestAccountDeletionCommand(reason=reason))

    async def scenario(stack: Stack, redis: Redis) -> list[Any]:
        return await asyncio.gather(
            request(stack, DeletionReason.USER_REQUEST),
            request(stack, DeletionReason.CONSENT_WITHDRAWN),
            return_exceptions=True,
        )

    results = run_with_stack(integration_settings, scenario)

    refused = [result for result in results if isinstance(result, Exception)]
    accepted = [result for result in results if not isinstance(result, Exception)]
    assert len(accepted) == 1, results
    assert [type(error) for error in refused] == [DeletionAlreadyRequestedError]
    assert refused[0].code == "DELETION_ALREADY_REQUESTED"
    state = _state(user.id)
    assert (state["status"], state["version"]) == ("deletion_requested", 2)
    assert len(state["deletions"]) == 1
    assert [hold.kind for hold in state["holds"]] == ["deletion"]
    withdrawn = state["deletions"][0].reason == "consent_withdrawn"
    assert [record.method for record in state["consents"]] == (["deletion"] if withdrawn else [])
    assert _event_names(state) == [
        *(["users.consent.changed"] if withdrawn else []),
        "users.user.deletion_requested",
        "users.user.status_changed",
    ]
    assert count_active_sessions(integration_client, user.id) == 0
    assert _redis_version(integration_settings, user.id) == 2


class _OutboxFailingOnDeletion(OutboxStore):
    async def emit(self, event: DomainEvent) -> Any:
        if event.name == "users.user.deletion_requested":
            raise OperationalError("INSERT INTO outbox_events", {}, Exception("synthetic outage"))
        return await super().emit(event)


def test_a_database_error_before_the_commit_leaves_the_account_untouched(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    open_session(integration_settings, user.id)

    async def failing_outbox(session: AsyncSession = Depends(get_db)) -> OutboxStore:
        return _OutboxFailingOnDeletion(session, client.app.state.event_registry)

    version_before = _warmed_redis_version(client, integration_settings, user)
    client.app.dependency_overrides[get_event_outbox] = failing_outbox

    response = _delete(client, user.access_token, CONSENT_WITHDRAWN)

    assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")
    state = _state(user.id)
    assert (state["status"], state["version"]) == ("active", 1)
    assert (state["deletion_requested_at"], state["deletion_due_on"]) == (None, None)
    assert (state["deletions"], state["holds"], state["consents"], state["events"]) == (
        [],
        [],
        [],
        [],
    )
    assert count_active_sessions(client, user.id) == 2
    assert _redis_version(integration_settings, user.id) == version_before


def test_a_granted_c5_is_withdrawn_by_the_deletion_request(
    client: TestClient, integration_settings: Any
) -> None:
    body = _body(SmsSignIn(client, integration_settings).registration_token())
    c5_document = {"document_type": "consent_c5_marketing", "version": "1.0"}
    body["consents"] = {
        **body["consents"],
        "c5_granted": True,
        "documents": [*body["consents"]["documents"], c5_document],
    }
    registered = _register(client, body)
    assert registered.status_code == 201, registered.text
    user_id = UUID(registered.json()["user_id"])

    response = _delete(client, registered.json()["tokens"]["access_token"])

    assert response.status_code == 202, response.text
    requested_at = datetime.fromisoformat(response.json()["requested_at"])
    state = _state(user_id)
    c5_records = [record for record in state["consents"] if record.consent_type == "c5"]
    assert [(record.granted, record.method) for record in c5_records] == [
        (True, "registration"),
        (False, "deletion"),
    ]
    assert (c5_records[-1].documents, c5_records[-1].recorded_at) == ([], requested_at)
    assert _event_names(state) == [
        "users.user.deletion_requested",
        "users.consent.changed",
        "users.user.status_changed",
    ]

    async def read(session: AsyncSession) -> Mapping[UUID, bool]:
        return await SqlAlchemyConsentRepository(session).get_marketing_consents([user_id])

    assert run_db_operation(read) == {user_id: False}


def test_the_deletion_due_date_skips_a_calendar_holiday(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)
    open_session(integration_settings, user.id)
    requested_at = datetime(2031, 3, 3, 10, 0, tzinfo=ALMATY)

    async def request(stack: Stack, redis: Redis) -> Any:
        async with integration_session_maker() as session:
            session.add(
                AppWorkingCalendarModel(
                    day=date(2031, 3, 10), is_working_day=False, note="synthetic holiday"
                )
            )
            await session.flush()
            use_case = RequestAccountDeletionUseCase(
                SqlAlchemyAccountHoldRepository(session),
                SqlAlchemyAccountDeletionRepository(session),
                SqlAlchemyConsentRepository(session),
                AppConfigsWorkingDayCalendarReader(SqlAlchemyWorkingCalendarRepository(session)),
                OutboxStore(session, stack.events),
                stack.sessions,
                stack.access_state,
                session,
                SqlAlchemyUnitOfWork(session),
                clock=lambda: requested_at,
            )
            return await use_case.execute(
                user.id, RequestAccountDeletionCommand(reason=DeletionReason.USER_REQUEST)
            )

    result = run_with_stack(integration_settings, request)

    # Fifteen weekdays after Monday 2031-03-03 end on 2031-03-24; the holiday moves it a day.
    assert result.deletion_due_on == date(2031, 3, 25)
