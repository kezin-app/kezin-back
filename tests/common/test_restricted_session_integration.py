"""Access validation and the restricted-session gate against the stack (story 2-2 matrix).

Users are seeded into the template users table and signed in through `SessionService`.
Statuses the template users table cannot hold (suspension, deletion date, reason and case) come
from an `AccountReader` double bound in place of the users reader.
"""

import asyncio
import logging
from collections.abc import Generator
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, cast
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import APIRouter, Depends, FastAPI, Response
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import func, select, update

from app.common.authorization.entities import CurrentPrincipal
from app.common.authorization.enums import UserRole
from app.common.authorization.redis_store import RedisAccessStateStore
from app.common.contracts.accounts import AccountSummary
from app.common.idempotency.dependency import IdempotentRequest
from app.common.idempotency.models import IdempotencyKeyModel
from app.common.idempotency.openapi import IDEMPOTENCY_RESPONSES
from app.core.authentication import CurrentPrincipalDep, RestrictedSessionAllowed, require_roles
from app.core.database import SqlAlchemyUnitOfWork, create_engine, create_session_maker
from app.core.dependencies import (
    build_event_registry,
    get_access_state_store,
    get_account_reader,
)
from app.core.idempotency import idempotent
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
from app.modules.users.application.operations.apply_account_hold_operation import (
    apply_account_hold,
)
from app.modules.users.domain.entities import NewAccountHold
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AccountHoldSource,
    StatusChangeCause,
    UserStatus,
)
from app.modules.users.domain.enums import UserRole as UsersUserRole
from app.modules.users.infrastructure.persistence.sqlalchemy_account_hold_repository import (
    SqlAlchemyAccountHoldRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from app.modules.users.public.account_reader import UsersAccountReader
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, create_authenticated_user, open_session

pytestmark = pytest.mark.integration

HANDLERS_LOGGER = "app.common.exceptions.handlers"
CLAIMS_LOGGER = "app.modules.auth.application.mappers.access_claims_mapper"
GATE_LOGGER = "app.common.authorization.restricted_session"
STATUS_UNTIL = datetime(2026, 12, 31, 18, 0, tzinfo=UTC)
CASE_ID = UUID("8f0b8a51-3c1e-4a53-9a8e-0d6a8f8b3c21")
TEST_PREFIX = "/v1/restricted-session-tests"
GENERIC_REASON_EN = "Kezin rules were violated"


@dataclass
class UseCaseProbe:
    executions: int = 0


def _test_router(probe: UseCaseProbe) -> APIRouter:
    router = APIRouter(prefix="/restricted-session-tests")

    @router.get("/default")
    async def default_route(principal: CurrentPrincipalDep) -> dict[str, Any]:
        probe.executions += 1
        return {"user_id": str(principal.user_id)}

    @router.get("/role-guarded")
    async def role_guarded_route(
        principal: Annotated[CurrentPrincipal, Depends(require_roles(UserRole.USER))],
    ) -> dict[str, Any]:
        probe.executions += 1
        return {"user_id": str(principal.user_id)}

    @router.get("/staff-guarded")
    async def staff_guarded_route(
        principal: Annotated[
            CurrentPrincipal, Depends(require_roles(UserRole.ADMIN, UserRole.SUPER_ADMIN))
        ],
    ) -> dict[str, Any]:
        probe.executions += 1
        return {"user_id": str(principal.user_id)}

    @router.get("/allowed")
    async def allowed_route(principal: RestrictedSessionAllowed) -> dict[str, Any]:
        probe.executions += 1
        restriction = principal.restriction
        return {
            "user_id": str(principal.user_id),
            "scope": principal.scope.value,
            "is_restricted": principal.is_restricted,
            "kind": None if restriction is None or restriction.kind is None else restriction.kind,
            "blocked_until": (
                None
                if restriction is None or restriction.blocked_until is None
                else restriction.blocked_until.isoformat()
            ),
            "status_reason_code": None if restriction is None else restriction.status_reason_code,
            "appeal_case_id": (
                None
                if restriction is None or restriction.appeal_case_id is None
                else str(restriction.appeal_case_id)
            ),
        }

    @router.post(
        "/notes",
        operation_id="tests_restricted_create_note",
        responses=IDEMPOTENCY_RESPONSES,
    )
    async def create_note(
        idempotency: Annotated[
            IdempotentRequest, Depends(idempotent("tests_restricted_create_note"))
        ],
    ) -> Response:
        probe.executions += 1
        return await idempotency.complete(201, {"created": True})

    @router.post(
        "/allowed-notes",
        operation_id="tests_restricted_create_allowed_note",
        responses=IDEMPOTENCY_RESPONSES,
    )
    async def create_allowed_note(
        idempotency: Annotated[
            IdempotentRequest,
            Depends(
                idempotent("tests_restricted_create_allowed_note", allow_restricted_session=True)
            ),
        ],
    ) -> Response:
        probe.executions += 1
        return await idempotency.complete(201, {"created": True})

    return router


class AccountReaderDouble:
    """Stands in for the interim `AccountReader` with statuses the template cannot store."""

    def __init__(self, summary: AccountSummary) -> None:
        self.summary = summary

    async def get_account_summary(self, user_id: UUID) -> AccountSummary | None:
        return self.summary if user_id == self.summary.user_id else None


@dataclass
class GateApi:
    client: TestClient
    application: FastAPI
    probe: UseCaseProbe
    settings: Any
    user_id: UUID
    access_token: str
    refresh_token: str

    def get(self, path: str, token: str | None = None, **headers: str) -> Any:
        return self.client.get(
            path, headers={**auth_headers(token or self.access_token), **headers}
        )

    def claims(self, token: str | None = None) -> dict[str, Any]:
        return jwt.decode(
            token or self.access_token,
            self.settings.jwt_secret_key,
            algorithms=[self.settings.jwt_algorithm],
        )

    def forged(self, *, secret: str | None = None, **claims: object) -> str:
        return jwt.encode(
            {**self.claims(), **claims},
            secret or self.settings.jwt_secret_key,
            algorithm=self.settings.jwt_algorithm,
        )

    def use_account(self, **fields: Any) -> None:
        """Bind an `AccountReader` double for this user and drop the cached access state."""
        summary = AccountSummary(
            user_id=self.user_id,
            role="user",
            status="active",
            status_until=None,
            status_reason_code=None,
            appeal_decision_id=None,
            deletion_due_on=None,
            authorization_version=int(self.claims()["ver"]),
        )
        double = AccountReaderDouble(replace(summary, **fields))
        self.application.dependency_overrides[get_account_reader] = lambda: double
        self.forget_access_state()

    def forget_access_state(self) -> None:
        async def command() -> None:
            redis = Redis.from_url(self.settings.redis_url)
            try:
                keys = [key async for key in redis.scan_iter(match="auth:*")]
                keys += [key async for key in redis.scan_iter(match="authz:*")]
                if keys:
                    await redis.delete(*keys)
            finally:
                await redis.aclose()

        asyncio.run(command())

    def db(self, statement: Any) -> Any:
        async def command() -> Any:
            engine = create_engine(
                self.settings.database_url_async,
                connect_timeout=self.settings.database_connect_timeout,
            )
            try:
                async with create_session_maker(engine)() as session:
                    result = await session.execute(statement)
                    value = result.scalar() if statement.is_select else None
                    await session.commit()
                    return value
            finally:
                await engine.dispose()

        return asyncio.run(command())

    def set_status(self, status: UserStatus, *, bump_version: bool = False) -> None:
        values: dict[str, Any] = {"status": status.value}
        if bump_version:
            values["authorization_version"] = UserModel.authorization_version + 1
        self.db(update(UserModel).where(UserModel.id == self.user_id).values(**values))
        # The summary cache holds a status for 60 seconds (Q-E2-8); tests expire it now.
        self.forget_access_state()


def _gate_api(
    client: TestClient, settings: Any, *, status: UserStatus = UserStatus.ACTIVE
) -> GateApi:
    probe = UseCaseProbe()
    application = client.app
    assert isinstance(application, FastAPI)
    application.include_router(_test_router(probe), prefix="/v1")
    user = create_authenticated_user(client, settings, status=status)
    return GateApi(
        client, application, probe, settings, user.id, user.access_token, user.refresh_token
    )


@pytest.fixture()
def gate_api(integration_client: TestClient, integration_settings: Any) -> Generator[GateApi]:
    application = integration_client.app
    assert isinstance(application, FastAPI)
    routes_before = list(application.router.routes)
    try:
        yield _gate_api(integration_client, integration_settings)
    finally:
        application.router.routes[:] = routes_before


# --- active user ---------------------------------------------------------------------------


def test_active_user_with_a_fresh_full_scope_token_passes_every_route(gate_api: GateApi) -> None:
    assert gate_api.claims()["scope"] == "full"

    assert gate_api.get(f"{TEST_PREFIX}/default").status_code == 200
    assert gate_api.get(f"{TEST_PREFIX}/role-guarded").status_code == 200
    allowed = gate_api.get(f"{TEST_PREFIX}/allowed")
    assert allowed.status_code == 200
    assert allowed.json()["is_restricted"] is False
    assert gate_api.probe.executions == 3
    assert gate_api.get("/v1/users/me").status_code == 200
    assert gate_api.get("/v1/auth/sessions").status_code == 200


def test_issued_token_carries_exactly_the_contract_claims(gate_api: GateApi) -> None:
    claims = gate_api.claims()

    assert set(claims) == {"sub", "sid", "kind", "role", "scope", "ver", "iat", "exp"}
    assert claims["sub"] == str(gate_api.user_id)
    assert claims["kind"] == "app"
    assert claims["role"] == "user"
    assert claims["exp"] - claims["iat"] == 15 * 60


# --- sessions --------------------------------------------------------------------------------


@pytest.mark.parametrize("route", ["default", "allowed"])
def test_revoked_session_is_session_revoked(gate_api: GateApi, route: str) -> None:
    gate_api.get(f"{TEST_PREFIX}/default")  # caches the session as active
    sign_out = gate_api.client.post(
        "/v1/auth/sign-out",
        headers=auth_headers(gate_api.access_token),
        json={"scope": "this_device"},
    )
    assert sign_out.status_code == 200
    executions = gate_api.probe.executions

    response = gate_api.get(f"{TEST_PREFIX}/{route}")

    assert_error_response(response, status=401, error_code="SESSION_REVOKED")
    assert gate_api.probe.executions == executions


@pytest.mark.parametrize("route", ["default", "allowed"])
def test_expired_session_is_session_expired(gate_api: GateApi, route: str) -> None:
    gate_api.db(
        update(AuthSessionModel)
        .where(AuthSessionModel.user_id == gate_api.user_id)
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    gate_api.forget_access_state()

    response = gate_api.get(f"{TEST_PREFIX}/{route}")

    assert_error_response(response, status=401, error_code="SESSION_EXPIRED")
    assert gate_api.probe.executions == 0


@pytest.mark.parametrize("route", ["default", "allowed"])
def test_expired_access_token_is_token_expired(gate_api: GateApi, route: str) -> None:
    expired_at = datetime.now(UTC) - timedelta(minutes=5)

    response = gate_api.get(
        f"{TEST_PREFIX}/{route}", gate_api.forged(exp=int(expired_at.timestamp()))
    )

    assert_error_response(response, status=401, error_code="TOKEN_EXPIRED")
    assert gate_api.probe.executions == 0


@pytest.mark.parametrize("route", ["default", "allowed"])
def test_bad_signature_is_an_invalid_token(gate_api: GateApi, route: str) -> None:
    token = gate_api.forged(secret="another-synthetic-secret-key-of-32-bytes")

    response = gate_api.get(f"{TEST_PREFIX}/{route}", token)

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")
    assert gate_api.probe.executions == 0


# --- authorization version ----------------------------------------------------------------------


@pytest.mark.parametrize("cache", ["warm", "cold"])
def test_token_behind_the_authorization_version_is_invalid(gate_api: GateApi, cache: str) -> None:
    assert gate_api.get(f"{TEST_PREFIX}/default").status_code == 200
    gate_api.db(
        update(UserModel)
        .where(UserModel.id == gate_api.user_id)
        .values(authorization_version=UserModel.authorization_version + 1)
    )
    if cache == "cold":
        gate_api.forget_access_state()
    else:
        asyncio.run(_set_version(gate_api, int(gate_api.claims()["ver"]) + 1))

    response = gate_api.get(f"{TEST_PREFIX}/allowed")

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")
    assert gate_api.probe.executions == 1


async def _set_version(gate_api: GateApi, version: int) -> None:
    redis = Redis.from_url(gate_api.settings.redis_url)
    try:
        await RedisAccessStateStore(redis, ttl_seconds=60).set_authorization_version(
            gate_api.user_id, version
        )
    finally:
        await redis.aclose()


class _NoRevocation:
    async def revoke_all_sessions(self, *args: Any) -> int:
        raise AssertionError("a ban revokes nothing")


def _apply_ban_hold(settings: Any, user_id: UUID) -> None:
    """A ban through the single status writer, committed through the unit of work (AD-10)."""

    async def command() -> None:
        engine = create_engine(
            settings.database_url_async, connect_timeout=settings.database_connect_timeout
        )
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        try:
            async with create_session_maker(engine)() as session:
                await apply_account_hold(
                    SqlAlchemyAccountHoldRepository(session),
                    OutboxStore(session, build_event_registry()),
                    cast(Any, _NoRevocation()),
                    RedisAccessStateStore(redis, ttl_seconds=60),
                    session,
                    user_id=user_id,
                    add=NewAccountHold(
                        kind=AccountHoldKind.BAN,
                        source=AccountHoldSource.REPORTS_ACTION,
                        source_ref=uuid4(),
                        starts_at=datetime.now(UTC),
                    ),
                    cause=StatusChangeCause.MODERATION_APPLIED,
                    now=datetime.now(UTC),
                )
                await SqlAlchemyUnitOfWork(session).commit()
        finally:
            await redis.aclose()
            await engine.dispose()

    asyncio.run(command())


def test_a_ban_hold_invalidates_the_old_token_right_after_the_commit(
    integration_client: TestClient, integration_settings: Any
) -> None:
    api = _gate_api(integration_client, integration_settings)
    assert api.get(f"{TEST_PREFIX}/default").status_code == 200

    _apply_ban_hold(integration_settings, api.user_id)

    assert_error_response(api.get(f"{TEST_PREFIX}/allowed"), status=401, error_code="INVALID_TOKEN")


def _apply_deletion_hold(settings: Any, user_id: UUID) -> None:
    """A deletion through the single status writer with the real `SessionService`, committed
    through the unit of work (AD-10; retro X5)."""

    async def command() -> None:
        engine = create_engine(
            settings.database_url_async, connect_timeout=settings.database_connect_timeout
        )
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        events = build_event_registry()
        sessions = AuthSessionService(
            repository_for=SqlAlchemyAuthRepository,
            account_reader_for=UsersAccountReader,
            outbox_for=lambda session: OutboxStore(session, events),
            tokens=JwtAccessTokenSigner(
                secret=settings.jwt_secret_key,
                algorithm=settings.jwt_algorithm,
                access_expire_minutes=settings.access_token_expire_minutes,
            ),
            refresh_tokens=OpaqueRefreshTokenGenerator(),
            access_state=RedisAccessStateStore(redis, ttl_seconds=60),
            refresh_expire_days=30,
        )
        try:
            async with create_session_maker(engine)() as session:
                await apply_account_hold(
                    SqlAlchemyAccountHoldRepository(session),
                    OutboxStore(session, events),
                    sessions,
                    RedisAccessStateStore(redis, ttl_seconds=60),
                    session,
                    user_id=user_id,
                    add=NewAccountHold(
                        kind=AccountHoldKind.DELETION,
                        source=AccountHoldSource.USER,
                        source_ref=uuid4(),
                        starts_at=datetime.now(UTC),
                    ),
                    cause=StatusChangeCause.DELETION_REQUESTED,
                    now=datetime.now(UTC),
                )
                await SqlAlchemyUnitOfWork(session).commit()
        finally:
            await redis.aclose()
            await engine.dispose()

    asyncio.run(command())


def _active_session_count(api: GateApi) -> int:
    return api.db(
        select(func.count())
        .select_from(AuthSessionModel)
        .where(AuthSessionModel.user_id == api.user_id, AuthSessionModel.revoked_at.is_(None))
    )


def test_a_deletion_hold_revokes_every_session_and_the_old_token_is_refused(
    integration_client: TestClient, integration_settings: Any
) -> None:
    api = _gate_api(integration_client, integration_settings)
    open_session(integration_settings, api.user_id)
    assert api.get(f"{TEST_PREFIX}/default").status_code == 200
    assert _active_session_count(api) == 2

    _apply_deletion_hold(integration_settings, api.user_id)

    assert _active_session_count(api) == 0
    response = api.get(f"{TEST_PREFIX}/allowed")
    error_code = response.json()["details"]["error_code"]
    assert (response.status_code, error_code) in {
        (401, "SESSION_REVOKED"),
        (403, "ACCOUNT_DELETION_PENDING"),
    }
    assert_error_response(response, status=response.status_code, error_code=error_code)


# --- banned and suspended accounts -----------------------------------------------------------


@pytest.mark.parametrize("route", ["default", "role-guarded"])
def test_full_scope_token_of_a_user_banned_since_issue_is_rejected_before_the_use_case(
    gate_api: GateApi,
    caplog: pytest.LogCaptureFixture,
    route: str,
) -> None:
    caplog.set_level(logging.WARNING)
    assert gate_api.claims()["scope"] == "full"
    gate_api.set_status(UserStatus.BANNED)

    response = gate_api.get(f"{TEST_PREFIX}/{route}", **{"Accept-Language": "en"})

    body = assert_error_response(response, status=403, error_code="ACCOUNT_BANNED")
    assert body["message"] == "Your account is blocked"
    assert body["details"]["type"] == "full_screen"
    assert body["details"]["status_reason"] == GENERIC_REASON_EN
    assert "blocked_until" not in body["details"]
    assert "appeal_case_id" not in body["details"]
    assert gate_api.probe.executions == 0
    records = [
        record
        for record in caplog.records
        if record.name == HANDLERS_LOGGER and "code=ACCOUNT_BANNED" in record.getMessage()
    ]
    assert [record.levelno for record in records] == [logging.WARNING]
    assert gate_api.access_token not in caplog.text
    assert [r for r in caplog.records if r.name == GATE_LOGGER] == []


def test_banned_user_signs_in_to_a_restricted_session(
    integration_client: TestClient, integration_settings: Any
) -> None:
    api = _gate_api(integration_client, integration_settings, status=UserStatus.BANNED)

    assert api.claims()["scope"] == "account_restricted"
    assert_error_response(
        api.get(f"{TEST_PREFIX}/default"), status=403, error_code="ACCOUNT_BANNED"
    )
    allowed = api.get(f"{TEST_PREFIX}/allowed")
    assert allowed.status_code == 200
    assert allowed.json()["scope"] == "account_restricted"
    assert allowed.json()["kind"] == "banned"
    assert api.get("/v1/users/me").status_code == 200
    assert api.get("/v1/auth/sessions").status_code == 200
    assert_error_response(api.get("/v1/users/me/profile"), status=403, error_code="ACCOUNT_BANNED")


@pytest.mark.parametrize(
    ("status", "error_code"),
    [("suspended", "ACCOUNT_SUSPENDED"), ("banned", "ACCOUNT_BANNED")],
)
def test_rejection_carries_end_reason_and_appeal_case_from_the_account(
    gate_api: GateApi, status: str, error_code: str
) -> None:
    gate_api.use_account(
        status=status,
        status_until=STATUS_UNTIL,
        status_reason_code="no_such_reason_key",
        appeal_decision_id=CASE_ID,
    )

    response = gate_api.get(f"{TEST_PREFIX}/default", **{"Accept-Language": "en"})

    body = assert_error_response(response, status=403, error_code=error_code)
    assert datetime.fromisoformat(body["details"]["blocked_until"]) == STATUS_UNTIL
    assert body["details"]["status_reason"] == GENERIC_REASON_EN
    assert body["details"]["appeal_case_id"] == str(CASE_ID)
    assert gate_api.probe.executions == 0


@pytest.mark.parametrize(
    ("status", "language", "message", "reason"),
    [
        ("suspended", "ru", "Ваш аккаунт временно приостановлен", "Нарушены правила Kezin"),
        ("suspended", "kk", "Сіздің аккаунтыңыз уақытша тоқтатылған", "Kezin ережелері бұзылды"),
        ("banned", "en", "Your account is blocked", GENERIC_REASON_EN),
    ],
)
def test_rejection_message_and_reason_are_localized(
    gate_api: GateApi, status: str, language: str, message: str, reason: str
) -> None:
    gate_api.use_account(status=status)

    response = gate_api.get(f"{TEST_PREFIX}/default", **{"Accept-Language": language})

    assert response.status_code == 403
    assert response.json()["message"] == message
    assert response.json()["details"]["status_reason"] == reason


def test_suspension_whose_end_has_passed_is_still_rejected_until_users_lifts_it(
    gate_api: GateApi,
) -> None:
    ended_at = datetime(2025, 1, 31, 18, 0, tzinfo=UTC)
    gate_api.use_account(status="suspended", status_until=ended_at)

    response = gate_api.get(f"{TEST_PREFIX}/default")

    body = assert_error_response(response, status=403, error_code="ACCOUNT_SUSPENDED")
    assert datetime.fromisoformat(body["details"]["blocked_until"]) == ended_at


def test_opt_in_route_accepts_a_restricted_session_and_exposes_the_restriction(
    gate_api: GateApi,
) -> None:
    gate_api.use_account(
        status="suspended",
        status_until=STATUS_UNTIL,
        status_reason_code="spam",
        appeal_decision_id=CASE_ID,
    )

    response = gate_api.get(f"{TEST_PREFIX}/allowed")

    assert response.status_code == 200
    assert response.json() == {
        "user_id": str(gate_api.user_id),
        "scope": "full",
        "is_restricted": True,
        "kind": "suspended",
        "blocked_until": STATUS_UNTIL.isoformat(),
        "status_reason_code": "spam",
        "appeal_case_id": str(CASE_ID),
    }
    assert gate_api.probe.executions == 1


def test_restricted_scope_of_a_reactivated_account_is_a_ban_naming_the_defect(
    integration_client: TestClient,
    integration_settings: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger=GATE_LOGGER)
    api = _gate_api(integration_client, integration_settings, status=UserStatus.BANNED)
    api.set_status(UserStatus.ACTIVE)

    response = api.get(f"{TEST_PREFIX}/default")

    assert_error_response(response, status=403, error_code="ACCOUNT_BANNED")
    defects = [record for record in caplog.records if record.name == GATE_LOGGER]
    assert [record.levelno for record in defects] == [logging.WARNING]
    assert defects[0].defect == "restricted_scope_without_restricted_status"
    assert api.get(f"{TEST_PREFIX}/allowed").json()["kind"] is None


def test_restricted_admin_gets_the_account_code_on_a_staff_role_route(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    application = integration_client.app
    assert isinstance(application, FastAPI)
    routes_before = list(application.router.routes)
    application.include_router(_test_router(UseCaseProbe()), prefix="/v1")
    try:
        _assert_restricted_admin_account_code(integration_client, integration_settings)
    finally:
        application.router.routes[:] = routes_before


def _assert_restricted_admin_account_code(
    integration_client: TestClient, integration_settings: Any
) -> None:
    admin = create_authenticated_user(
        integration_client, integration_settings, role=UsersUserRole.ADMIN
    )
    staff_route = f"{TEST_PREFIX}/staff-guarded"
    assert (
        integration_client.get(staff_route, headers=auth_headers(admin.access_token)).status_code
        == 200
    )
    integration_client.app.dependency_overrides[get_account_reader] = (  # type: ignore[attr-defined]
        lambda: AccountReaderDouble(
            AccountSummary(
                user_id=admin.id,
                role="admin",
                status="suspended",
                status_until=None,
                status_reason_code=None,
                appeal_decision_id=None,
                deletion_due_on=None,
                authorization_version=int(
                    jwt.decode(
                        admin.access_token,
                        integration_settings.jwt_secret_key,
                        algorithms=[integration_settings.jwt_algorithm],
                    )["ver"]
                ),
            )
        )
    )
    asyncio.run(_flush_redis(integration_settings))

    response = integration_client.get(staff_route, headers=auth_headers(admin.access_token))

    assert_error_response(response, status=403, error_code="ACCOUNT_SUSPENDED")


async def _flush_redis(settings: Any) -> None:
    redis = Redis.from_url(settings.redis_url)
    try:
        await redis.flushdb()
    finally:
        await redis.aclose()


# --- deletion pending ------------------------------------------------------------------------


@pytest.mark.parametrize("route", ["default", "allowed"])
def test_deletion_pending_account_is_refused_with_its_due_date(
    gate_api: GateApi, route: str
) -> None:
    gate_api.use_account(status="deletion_requested", deletion_due_on=date(2026, 12, 10))

    response = gate_api.get(f"{TEST_PREFIX}/{route}")

    body = assert_error_response(response, status=403, error_code="ACCOUNT_DELETION_PENDING")
    assert body["details"]["deletion_due_on"] == "2026-12-10"
    assert gate_api.probe.executions == 0


def test_deletion_pending_template_user_is_refused(gate_api: GateApi) -> None:
    gate_api.set_status(UserStatus.DELETION_REQUESTED)

    response = gate_api.get("/v1/users/me")

    body = assert_error_response(response, status=403, error_code="ACCOUNT_DELETION_PENDING")
    assert "deletion_due_on" not in body["details"]


def test_deleted_account_is_an_invalid_token(gate_api: GateApi) -> None:
    gate_api.set_status(UserStatus.DELETED)

    response = gate_api.get(f"{TEST_PREFIX}/allowed")

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")


# --- old tokens and unknown claims ---------------------------------------------------------------


@pytest.mark.parametrize("route", ["default", "allowed"])
@pytest.mark.parametrize(
    "claims",
    [
        {"scope": "account_restricted", "restriction": "suspended"},
        {"scope": "account_restricted", "blocked_until": 1_800_000_000},
        {"typ": "access", "av": 1},
    ],
)
def test_old_token_with_provisional_claims_is_an_invalid_token_with_a_warning(
    gate_api: GateApi,
    caplog: pytest.LogCaptureFixture,
    route: str,
    claims: dict[str, object],
) -> None:
    caplog.set_level(logging.WARNING)
    token = gate_api.forged(**claims)

    response = gate_api.get(f"{TEST_PREFIX}/{route}", token)

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")
    assert gate_api.probe.executions == 0
    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.name == CLAIMS_LOGGER and record.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert "unknown_claim" in warnings[0]
    assert token not in caplog.text


@pytest.mark.parametrize("scope", ["FULL", "admin", ""])
def test_unknown_scope_is_an_invalid_token(gate_api: GateApi, scope: str) -> None:
    response = gate_api.get(f"{TEST_PREFIX}/allowed", gate_api.forged(scope=scope))

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")


# --- Redis failure ---------------------------------------------------------------------------


def test_redis_failure_is_dependency_unavailable_not_a_cache_miss(
    gate_api: GateApi,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.ERROR, logger=HANDLERS_LOGGER)
    unreachable = Redis(host="127.0.0.1", port=9, socket_connect_timeout=0.2)
    gate_api.application.dependency_overrides[get_access_state_store] = lambda: (
        RedisAccessStateStore(unreachable, ttl_seconds=60)
    )
    try:
        response = gate_api.get(f"{TEST_PREFIX}/allowed")
    finally:
        asyncio.run(unreachable.aclose())

    assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")
    assert gate_api.probe.executions == 0
    errors = [
        record
        for record in caplog.records
        if record.name == HANDLERS_LOGGER and "DEPENDENCY_UNAVAILABLE" in record.getMessage()
    ]
    assert [record.levelno for record in errors] == [logging.ERROR]
    assert gate_api.access_token not in caplog.text


# --- idempotent routes -------------------------------------------------------------------------


def _idempotency_key_count(gate_api: GateApi) -> int:
    return int(gate_api.db(select(func.count()).select_from(IdempotencyKeyModel)))


def _post_note(gate_api: GateApi, resource: str) -> Any:
    return gate_api.client.post(
        f"{TEST_PREFIX}/{resource}",
        headers={**auth_headers(gate_api.access_token), "Idempotency-Key": str(uuid4())},
        json={},
    )


def test_restricted_session_on_a_plain_idempotent_route_is_rejected_without_a_key(
    gate_api: GateApi,
) -> None:
    gate_api.set_status(UserStatus.BANNED)

    response = _post_note(gate_api, "notes")

    assert_error_response(response, status=403, error_code="ACCOUNT_BANNED")
    assert gate_api.probe.executions == 0
    assert _idempotency_key_count(gate_api) == 0


def test_restricted_session_on_an_opted_in_idempotent_route_proceeds(gate_api: GateApi) -> None:
    gate_api.set_status(UserStatus.BANNED)

    response = _post_note(gate_api, "allowed-notes")

    assert response.status_code == 201
    assert response.json() == {"created": True}
    assert gate_api.probe.executions == 1
    assert _idempotency_key_count(gate_api) == 1
