import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import uuid4

import jwt
import pytest
from fastapi import APIRouter, Depends, FastAPI, Response
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import func, select, update

from app.common.authorization.entities import CurrentPrincipal
from app.common.authorization.enums import UserRole
from app.common.idempotency.dependency import IdempotentRequest
from app.common.idempotency.models import IdempotencyKeyModel
from app.common.idempotency.openapi import IDEMPOTENCY_RESPONSES
from app.core.authentication import CurrentPrincipalDep, RestrictedSessionAllowed, require_roles
from app.core.database import create_engine, create_session_maker
from app.core.idempotency import idempotent
from app.modules.users.domain.enums import UserRole as UsersUserRole
from app.modules.users.domain.enums import UserStatus
from app.modules.users.infrastructure.sqlalchemy_models import UserModel
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, create_authenticated_user

pytestmark = pytest.mark.integration

HANDLERS_LOGGER = "app.common.exceptions.handlers"
CLAIMS_LOGGER = "app.modules.auth.application.token_claims"
GATE_LOGGER = "app.common.authorization.restricted_session"
BLOCKED_UNTIL = datetime(2026, 12, 31, 18, 0, tzinfo=UTC)
TEST_PREFIX = "/v1/restricted-session-tests"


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

    @router.get("/allowed")
    async def allowed_route(principal: RestrictedSessionAllowed) -> dict[str, Any]:
        probe.executions += 1
        restriction = principal.restriction
        return {
            "user_id": str(principal.user_id),
            "is_restricted": principal.is_restricted,
            "restriction": None if restriction is None else restriction.restriction,
            "kind": None if restriction is None or restriction.kind is None else restriction.kind,
            "blocked_until": (
                None
                if restriction is None or restriction.blocked_until is None
                else restriction.blocked_until.isoformat()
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


@dataclass
class GateApi:
    client: TestClient
    probe: UseCaseProbe
    settings: Any
    access_token: str

    def token(self, *, secret: str | None = None, **claims: object) -> str:
        payload = jwt.decode(
            self.access_token,
            self.settings.jwt_secret_key,
            algorithms=[self.settings.jwt_algorithm],
        )
        payload.update(claims)
        return jwt.encode(
            payload,
            secret or self.settings.jwt_secret_key,
            algorithm=self.settings.jwt_algorithm,
        )

    def restricted(self, **claims: object) -> str:
        return self.token(scope="account_restricted", **claims)

    def get(self, path: str, token: str) -> Any:
        return self.client.get(path, headers=auth_headers(token))


@pytest.fixture()
def gate_api(integration_client: TestClient, integration_settings: Any) -> GateApi:
    probe = UseCaseProbe()
    application = integration_client.app
    assert isinstance(application, FastAPI)
    application.include_router(_test_router(probe), prefix="/v1")
    user = create_authenticated_user(integration_client, integration_settings)
    return GateApi(integration_client, probe, integration_settings, user.access_token)


# --- normal token ----------------------------------------------------------------------------


def test_token_without_scope_behaves_as_before_on_every_route(gate_api: GateApi) -> None:
    token = gate_api.access_token

    assert gate_api.get(f"{TEST_PREFIX}/default", token).status_code == 200
    assert gate_api.get(f"{TEST_PREFIX}/role-guarded", token).status_code == 200
    allowed = gate_api.get(f"{TEST_PREFIX}/allowed", token)
    assert allowed.status_code == 200
    assert allowed.json()["is_restricted"] is False
    assert gate_api.probe.executions == 3
    assert gate_api.get("/v1/users/me", token).status_code == 200
    assert gate_api.get("/v1/auth/sessions", token).status_code == 200


# --- restricted token on default and role-guarded routes ------------------------------------


@pytest.mark.parametrize("route", ["default", "role-guarded"])
@pytest.mark.parametrize(
    ("claims", "error_code", "defect"),
    [
        ({"restriction": "suspended"}, "ACCOUNT_SUSPENDED", None),
        ({"restriction": "banned"}, "ACCOUNT_BANNED", None),
        ({}, "ACCOUNT_BANNED", "restriction_claim_missing"),
        ({"restriction": "frozen"}, "ACCOUNT_BANNED", "restriction_claim_unknown"),
    ],
)
def test_restricted_token_is_rejected_before_the_use_case_runs(
    gate_api: GateApi,
    caplog: pytest.LogCaptureFixture,
    route: str,
    claims: dict[str, object],
    error_code: str,
    defect: str | None,
) -> None:
    caplog.set_level(logging.WARNING, logger=HANDLERS_LOGGER)
    caplog.set_level(logging.WARNING, logger=GATE_LOGGER)
    token = gate_api.restricted(**claims)

    response = gate_api.get(f"{TEST_PREFIX}/{route}", token)

    body = assert_error_response(response, status=403, error_code=error_code)
    assert body["details"]["type"] == "full_screen"
    assert "blocked_until" not in body["details"]
    assert gate_api.probe.executions == 0
    records = [
        record
        for record in caplog.records
        if record.name == HANDLERS_LOGGER and f"code={error_code}" in record.getMessage()
    ]
    assert [record.levelno for record in records] == [logging.WARNING]
    assert token not in caplog.text
    defect_records = [record for record in caplog.records if record.name == GATE_LOGGER]
    if defect is None:
        assert defect_records == []
    else:
        assert [record.levelno for record in defect_records] == [logging.WARNING]
        assert defect_records[0].defect == defect
        assert f"defect={defect}" in defect_records[0].getMessage()


@pytest.mark.parametrize(
    ("restriction", "error_code"),
    [("suspended", "ACCOUNT_SUSPENDED"), ("banned", "ACCOUNT_BANNED"), (None, "ACCOUNT_BANNED")],
)
def test_rejection_carries_blocked_until_when_the_token_has_it(
    gate_api: GateApi,
    restriction: str | None,
    error_code: str,
) -> None:
    claims: dict[str, object] = {"blocked_until": int(BLOCKED_UNTIL.timestamp())}
    if restriction is not None:
        claims["restriction"] = restriction

    response = gate_api.get(f"{TEST_PREFIX}/default", gate_api.restricted(**claims))

    body = assert_error_response(response, status=403, error_code=error_code)
    assert datetime.fromisoformat(body["details"]["blocked_until"]) == BLOCKED_UNTIL


def test_suspension_whose_end_has_passed_is_still_rejected_with_the_value_as_is(
    gate_api: GateApi,
) -> None:
    ended_at = datetime(2025, 1, 31, 18, 0, tzinfo=UTC)
    token = gate_api.restricted(restriction="suspended", blocked_until=int(ended_at.timestamp()))

    response = gate_api.get(f"{TEST_PREFIX}/default", token)

    body = assert_error_response(response, status=403, error_code="ACCOUNT_SUSPENDED")
    assert datetime.fromisoformat(body["details"]["blocked_until"]) == ended_at
    assert gate_api.probe.executions == 0


@pytest.mark.parametrize(
    ("restriction", "language", "expected"),
    [
        ("suspended", "en", "Your account is temporarily suspended"),
        ("suspended", "ru", "Ваш аккаунт временно приостановлен"),
        ("suspended", "kk", "Сіздің аккаунтыңыз уақытша тоқтатылған"),
        ("banned", "en", "Your account is blocked"),
        ("banned", "ru", "Ваш аккаунт заблокирован"),
        ("banned", "kk", "Сіздің аккаунтыңыз бұғатталған"),
    ],
)
def test_rejection_message_is_localized(
    gate_api: GateApi,
    restriction: str,
    language: str,
    expected: str,
) -> None:
    response = gate_api.client.get(
        f"{TEST_PREFIX}/default",
        headers={
            **auth_headers(gate_api.restricted(restriction=restriction)),
            "Accept-Language": language,
        },
    )

    assert response.status_code == 403
    assert response.json()["message"] == expected


def test_restricted_admin_gets_the_account_code_on_a_staff_role_route(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    admin = create_authenticated_user(
        integration_client,
        integration_settings,
        role=UsersUserRole.ADMIN,
    )
    api = GateApi(integration_client, UseCaseProbe(), integration_settings, admin.access_token)

    assert api.get("/v1/users", admin.access_token).status_code == 200
    response = api.get("/v1/users", api.restricted(restriction="suspended"))

    assert_error_response(response, status=403, error_code="ACCOUNT_SUSPENDED")


def test_restricted_token_on_a_role_route_it_lacks_the_role_for_gets_the_account_code(
    gate_api: GateApi,
) -> None:
    response = gate_api.get("/v1/users", gate_api.restricted(restriction="banned"))

    assert_error_response(response, status=403, error_code="ACCOUNT_BANNED")


def test_template_default_route_rejects_a_restricted_token(gate_api: GateApi) -> None:
    response = gate_api.get("/v1/users/me/profile", gate_api.restricted(restriction="suspended"))

    assert_error_response(response, status=403, error_code="ACCOUNT_SUSPENDED")


# --- opt-in routes ---------------------------------------------------------------------------


def test_opt_in_route_accepts_a_restricted_token_and_exposes_the_restriction(
    gate_api: GateApi,
) -> None:
    token = gate_api.restricted(
        restriction="suspended",
        blocked_until=int(BLOCKED_UNTIL.timestamp()),
    )

    response = gate_api.get(f"{TEST_PREFIX}/allowed", token)

    assert response.status_code == 200
    assert response.json()["is_restricted"] is True
    assert response.json()["kind"] == "suspended"
    assert datetime.fromisoformat(response.json()["blocked_until"]) == BLOCKED_UNTIL
    assert gate_api.probe.executions == 1


def test_opt_in_route_accepts_an_unknown_restriction_without_a_kind(gate_api: GateApi) -> None:
    response = gate_api.get(f"{TEST_PREFIX}/allowed", gate_api.restricted(restriction="frozen"))

    assert response.status_code == 200
    assert response.json()["restriction"] == "frozen"
    assert response.json()["kind"] is None


def test_template_opt_in_routes_accept_a_restricted_token(gate_api: GateApi) -> None:
    token = gate_api.restricted(restriction="banned")

    assert gate_api.get("/v1/users/me", token).status_code == 200
    assert gate_api.get("/v1/auth/sessions", token).status_code == 200
    response = gate_api.client.delete(
        f"/v1/auth/sessions/{uuid4()}",
        headers=auth_headers(token),
    )
    assert_error_response(response, status=404, error_code="SESSION_NOT_FOUND")


# --- invalid tokens ----------------------------------------------------------------------------


@pytest.mark.parametrize("route", ["default", "allowed"])
def test_restricted_token_with_a_bad_signature_is_invalid(gate_api: GateApi, route: str) -> None:
    token = gate_api.token(
        scope="account_restricted",
        restriction="suspended",
        secret="another-synthetic-secret-key-of-32-bytes",
    )

    response = gate_api.get(f"{TEST_PREFIX}/{route}", token)

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")
    assert gate_api.probe.executions == 0


@pytest.mark.parametrize("route", ["default", "allowed"])
def test_expired_restricted_token_is_expired(gate_api: GateApi, route: str) -> None:
    expired_at = datetime.now(UTC) - timedelta(minutes=5)
    token = gate_api.restricted(restriction="suspended", exp=int(expired_at.timestamp()))

    response = gate_api.get(f"{TEST_PREFIX}/{route}", token)

    assert_error_response(response, status=401, error_code="TOKEN_EXPIRED")
    assert gate_api.probe.executions == 0


@pytest.mark.parametrize("route", ["default", "allowed"])
def test_restricted_token_of_a_revoked_session_is_revoked(gate_api: GateApi, route: str) -> None:
    token = gate_api.restricted(restriction="suspended")
    logout = gate_api.client.post("/v1/auth/logout", headers=auth_headers(gate_api.access_token))
    assert logout.status_code == 200

    response = gate_api.get(f"{TEST_PREFIX}/{route}", token)

    assert_error_response(response, status=401, error_code="SESSION_REVOKED")
    assert gate_api.probe.executions == 0


@pytest.mark.parametrize("route", ["default", "allowed"])
@pytest.mark.parametrize("scope", ["FULL", "admin", ""])
def test_unknown_scope_is_an_invalid_token_with_a_warning(
    gate_api: GateApi,
    caplog: pytest.LogCaptureFixture,
    route: str,
    scope: str,
) -> None:
    caplog.set_level(logging.WARNING)
    token = gate_api.token(scope=scope, restriction="suspended")

    response = gate_api.get(f"{TEST_PREFIX}/{route}", token)

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")
    assert gate_api.probe.executions == 0
    warnings = [
        record
        for record in caplog.records
        if record.name == CLAIMS_LOGGER and record.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert "unknown_scope" in warnings[0].getMessage()
    assert token not in caplog.text


# --- scope full ------------------------------------------------------------------------------


def test_full_scope_token_passes_default_role_guarded_and_opt_in_routes(gate_api: GateApi) -> None:
    token = gate_api.token(scope="full")

    assert gate_api.get(f"{TEST_PREFIX}/default", token).status_code == 200
    assert gate_api.get(f"{TEST_PREFIX}/role-guarded", token).status_code == 200
    allowed = gate_api.get(f"{TEST_PREFIX}/allowed", token)
    assert allowed.status_code == 200
    assert allowed.json()["is_restricted"] is False
    assert gate_api.get("/v1/users/me/profile", token).status_code != 403
    assert gate_api.probe.executions == 3


@pytest.mark.parametrize("claims", [{"restriction": "suspended"}, {"blocked_until": 1_800_000_000}])
def test_full_scope_with_restriction_claims_is_an_invalid_token(
    gate_api: GateApi,
    claims: dict[str, object],
) -> None:
    response = gate_api.get(f"{TEST_PREFIX}/allowed", gate_api.token(scope="full", **claims))

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")
    assert gate_api.probe.executions == 0


# --- non-active users --------------------------------------------------------------------------


def _user_id_and_session_id(gate_api: GateApi) -> tuple[str, str]:
    payload = jwt.decode(
        gate_api.access_token,
        gate_api.settings.jwt_secret_key,
        algorithms=[gate_api.settings.jwt_algorithm],
    )
    return str(payload["sub"]), str(payload["sid"])


def _set_status_keeping_the_token(gate_api: GateApi, status: UserStatus) -> None:
    user_id, _ = _user_id_and_session_id(gate_api)

    async def command() -> None:
        engine = create_engine(
            gate_api.settings.database_url_async,
            connect_timeout=gate_api.settings.database_connect_timeout,
        )
        try:
            async with create_session_maker(engine)() as session:
                await session.execute(
                    update(UserModel).where(UserModel.id == user_id).values(status=status.value)
                )
                await session.commit()
        finally:
            await engine.dispose()

    asyncio.run(command())


def _forget_access_state(gate_api: GateApi) -> None:
    user_id, session_id = _user_id_and_session_id(gate_api)

    async def command() -> None:
        redis = Redis.from_url(gate_api.settings.redis_url)
        try:
            await redis.delete(f"authz:user:{user_id}:version", f"auth:session:{session_id}")
        finally:
            await redis.aclose()

    asyncio.run(command())


@pytest.mark.parametrize("status", [UserStatus.BLOCKED, UserStatus.DELETION_REQUESTED])
@pytest.mark.parametrize("cache", ["miss", "hit"])
def test_restricted_token_of_a_non_active_user_reaches_the_gate(
    gate_api: GateApi,
    status: UserStatus,
    cache: str,
) -> None:
    token = gate_api.restricted(restriction="suspended")
    _set_status_keeping_the_token(gate_api, status)

    for route in ("default", "allowed"):
        _forget_access_state(gate_api)
        if cache == "hit":
            assert gate_api.get(f"{TEST_PREFIX}/allowed", token).status_code == 200
        executions = gate_api.probe.executions

        response = gate_api.get(f"{TEST_PREFIX}/{route}", token)

        if route == "default":
            assert_error_response(response, status=403, error_code="ACCOUNT_SUSPENDED")
            assert gate_api.probe.executions == executions
        else:
            assert response.status_code == 200
            assert response.json()["is_restricted"] is True
            assert gate_api.probe.executions == executions + 1
    assert gate_api.get("/v1/users/me", token).status_code == 200


def test_unrestricted_token_of_a_non_active_user_stays_invalid_on_a_cache_miss(
    gate_api: GateApi,
) -> None:
    _set_status_keeping_the_token(gate_api, UserStatus.BLOCKED)
    _forget_access_state(gate_api)

    response = gate_api.get(f"{TEST_PREFIX}/allowed", gate_api.access_token)

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")


# --- idempotent routes -------------------------------------------------------------------------


def _idempotency_key_count(gate_api: GateApi) -> int:
    async def query() -> int:
        engine = create_engine(
            gate_api.settings.database_url_async,
            connect_timeout=gate_api.settings.database_connect_timeout,
        )
        try:
            async with create_session_maker(engine)() as session:
                result = await session.execute(
                    select(func.count()).select_from(IdempotencyKeyModel)
                )
                return int(result.scalar_one())
        finally:
            await engine.dispose()

    return asyncio.run(query())


def _post_note(gate_api: GateApi, resource: str, token: str) -> Any:
    return gate_api.client.post(
        f"{TEST_PREFIX}/{resource}",
        headers={**auth_headers(token), "Idempotency-Key": str(uuid4())},
        json={},
    )


def test_restricted_token_on_a_plain_idempotent_route_is_rejected_without_a_key(
    gate_api: GateApi,
) -> None:
    response = _post_note(gate_api, "notes", gate_api.restricted(restriction="banned"))

    assert_error_response(response, status=403, error_code="ACCOUNT_BANNED")
    assert gate_api.probe.executions == 0
    assert _idempotency_key_count(gate_api) == 0


def test_restricted_token_on_an_opted_in_idempotent_route_proceeds(gate_api: GateApi) -> None:
    response = _post_note(gate_api, "allowed-notes", gate_api.restricted(restriction="banned"))

    assert response.status_code == 201
    assert response.json() == {"created": True}
    assert gate_api.probe.executions == 1
    assert _idempotency_key_count(gate_api) == 1
