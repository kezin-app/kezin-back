import asyncio
import copy
import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

import pytest
from fastapi import APIRouter, Depends, FastAPI

from app.common.authorization.entities import CurrentPrincipal
from app.common.authorization.enums import UserRole
from app.common.authorization.exceptions import (
    AccountBannedError,
    AccountSuspendedError,
    localized_status_reason,
    restricted_session_error,
)
from app.common.authorization.restricted_session import (
    reject_restricted_session,
    restricted_session_allowed,
    restricted_session_gate,
    session_authenticator,
)
from app.common.authorization.restriction import (
    RestrictedSessionRejection,
    RestrictionDefect,
    RestrictionKind,
    SessionRestriction,
    SessionScope,
    restricted_session_rejection,
    session_restriction,
)
from app.common.idempotency.dependency import IdempotentRequest, idempotency_dependency
from app.common.localization import service as localization_service
from app.common.localization.service import reset_locale, set_locale
from app.common.responses.error_response import ErrorPresentation
from app.core.idempotency import idempotent
from app.main import create_app
from tests.restricted_sessions import (
    RouteDeclaration,
    contract_allowances,
    restricted_session_mismatches,
    route_declarations,
)
from tool.contracts.contract_check import load_contract, path_template

BLOCKED_UNTIL = datetime(2026, 12, 31, 18, 0, tzinfo=UTC)
CASE_ID = UUID("8f0b8a51-3c1e-4a53-9a8e-0d6a8f8b3c21")
# Served routes whose contract operation (same method and path) carries
# x-allow-restricted-session: true: the three auth session operations (story 2-3),
# `users_get_current_user` (story 3-4), the two account deletion operations (story 3-7) and the
# three data export operations (story 3-9).
OPTED_IN_ROUTES = {
    ("post", "/v1/auth/sign-out"),
    ("get", "/v1/auth/sessions"),
    ("delete", "/v1/auth/sessions/{session_id}"),
    ("get", "/v1/users/me"),
    ("get", "/v1/users/me/deletion-preview"),
    ("post", "/v1/users/me/deletion"),
    ("post", "/v1/users/me/data-exports"),
    ("get", "/v1/users/me/data-exports/{export_id}"),
    ("get", "/v1/users/me/data-exports/{export_id}/download"),
    ("get", "/v1/reports/cases/{case_id}"),
    ("get", "/v1/reports/decisions/{moderation_action_id}"),
    ("post", "/v1/appeals"),
    ("get", "/v1/reports/automated-decisions/{automated_decision_id}"),
    ("get", "/v1/requests"),
    ("get", "/v1/requests/summary"),
    ("get", "/v1/requests/{request_id}"),
    ("post", "/v1/events/{event_id}/participation/cancel-request"),
    ("post", "/v1/events/{event_id}/participation/leave"),
    ("post", "/v1/events/{event_id}/participation/waitlist/leave"),
}


def _principal(
    restriction: SessionRestriction | None = None,
    scope: SessionScope = SessionScope.FULL,
) -> CurrentPrincipal:
    return CurrentPrincipal(
        uuid4(), uuid4(), UserRole.USER, 1, scope=scope, restriction=restriction
    )


def _restriction(
    *,
    scope: SessionScope = SessionScope.FULL,
    status: str = "active",
    status_until: datetime | None = None,
    reason: str | None = None,
    case_id: UUID | None = None,
) -> SessionRestriction | None:
    return session_restriction(
        scope=scope,
        status=status,
        status_until=status_until,
        status_reason_code=reason,
        appeal_decision_id=case_id,
    )


# --- restriction from the account status and the scope -----------------------------------------


@pytest.mark.parametrize("scope", list(SessionScope))
@pytest.mark.parametrize(
    ("status", "kind"),
    [("suspended", RestrictionKind.SUSPENDED), ("banned", RestrictionKind.BANNED)],
)
def test_a_suspended_or_banned_status_restricts_the_session_whatever_its_scope(
    scope: SessionScope, status: str, kind: RestrictionKind
) -> None:
    restriction = _restriction(
        scope=scope, status=status, status_until=BLOCKED_UNTIL, reason="spam", case_id=CASE_ID
    )

    assert restriction == SessionRestriction(kind, BLOCKED_UNTIL, "spam", CASE_ID)


def test_an_active_account_with_a_full_scope_is_unrestricted() -> None:
    assert _restriction() is None


def test_a_restricted_scope_of_an_active_account_stays_restricted_without_a_kind() -> None:
    restriction = _restriction(scope=SessionScope.ACCOUNT_RESTRICTED)

    assert restriction == SessionRestriction(kind=None)


# --- gate decision -------------------------------------------------------------------------


def test_unrestricted_session_passes_the_gate() -> None:
    assert restricted_session_rejection(None) is None


@pytest.mark.parametrize("kind", list(RestrictionKind))
def test_restricted_session_is_rejected_by_its_account_status(kind: RestrictionKind) -> None:
    rejection = restricted_session_rejection(
        SessionRestriction(kind, BLOCKED_UNTIL, "spam", CASE_ID)
    )

    assert rejection == RestrictedSessionRejection(kind, BLOCKED_UNTIL, "spam", CASE_ID, None)


def test_status_and_scope_mismatch_is_a_ban_naming_the_defect() -> None:
    rejection = restricted_session_rejection(SessionRestriction(kind=None))

    assert rejection == RestrictedSessionRejection(
        RestrictionKind.BANNED, None, None, None, RestrictionDefect.STATUS_NOT_RESTRICTED
    )


def test_principal_exposes_its_restriction() -> None:
    restriction = SessionRestriction(RestrictionKind.SUSPENDED)

    assert _principal().is_restricted is False
    assert _principal(restriction).is_restricted is True
    assert _principal(restriction).restriction == restriction
    restricted_scope = _principal(restriction, SessionScope.ACCOUNT_RESTRICTED)
    assert restricted_scope.scope is SessionScope.ACCOUNT_RESTRICTED


def test_principal_refuses_a_restricted_scope_without_a_restriction() -> None:
    with pytest.raises(ValueError, match="scope account_restricted"):
        CurrentPrincipal(uuid4(), uuid4(), UserRole.USER, 1, scope=SessionScope.ACCOUNT_RESTRICTED)


# --- typed errors --------------------------------------------------------------------------


def _localized(locale: str, code: str | None) -> str:
    token = set_locale(locale)
    try:
        return localized_status_reason(code)
    finally:
        reset_locale(token)


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("en", "Kezin rules were violated"),
        ("ru", "Нарушены правила Kezin"),
        ("kk", "Kezin ережелері бұзылды"),
    ],
)
@pytest.mark.parametrize("code", [None, "", "no_such_reason"])
def test_status_reason_is_the_generic_text_without_a_known_reason_code(
    locale: str, expected: str, code: str | None
) -> None:
    assert _localized(locale, code) == expected


@pytest.fixture
def status_reason_translations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Registers a real `status_reason_<code>` key through the translation loader (deferred
    from auth story 2-2; the users epic adds reason codes, users story 3-10)."""
    texts = {"en": "Sexual-purpose event", "ru": "Событие сексуального характера", "kk": "Жыныстық"}
    for locale, text in texts.items():
        (tmp_path / f"{locale}.json").write_text(
            json.dumps({"status_reason_generic": "generic", "status_reason_p19": text}),
            encoding="utf-8",
        )
    monkeypatch.setattr(localization_service, "_TRANSLATIONS_DIR", tmp_path)
    localization_service._translations.cache_clear()
    yield
    localization_service._translations.cache_clear()


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("en", "Sexual-purpose event"),
        ("ru", "Событие сексуального характера"),
        ("kk", "Жыныстық"),
    ],
)
@pytest.mark.usefixtures("status_reason_translations")
def test_status_reason_is_the_text_of_a_known_reason_code(locale: str, expected: str) -> None:
    assert _localized(locale, "p19") == expected
    assert _localized(locale, "p20") == "generic"


@pytest.mark.usefixtures("status_reason_translations")
def test_a_suspension_error_carries_the_text_of_its_reason_code() -> None:
    token = set_locale("en")
    try:
        error = restricted_session_error(
            RestrictedSessionRejection(
                RestrictionKind.SUSPENDED, BLOCKED_UNTIL, "p19", CASE_ID, None
            )
        )
    finally:
        reset_locale(token)

    assert error.details["status_reason"] == "Sexual-purpose event"


def test_suspension_error_carries_end_time_reason_case_and_full_screen_presentation() -> None:
    error = restricted_session_error(
        RestrictedSessionRejection(RestrictionKind.SUSPENDED, BLOCKED_UNTIL, None, CASE_ID, None)
    )

    assert isinstance(error, AccountSuspendedError)
    assert error.code == "ACCOUNT_SUSPENDED"
    assert error.details == {
        "blocked_until": BLOCKED_UNTIL,
        "status_reason": localized_status_reason(None),
        "appeal_case_id": CASE_ID,
    }
    assert error.presentation is ErrorPresentation.FULL_SCREEN
    assert "defect" not in error.log_context


def test_ban_error_without_end_time_or_case_names_the_defect() -> None:
    error = restricted_session_error(
        RestrictedSessionRejection(
            RestrictionKind.BANNED, None, None, None, RestrictionDefect.STATUS_NOT_RESTRICTED
        )
    )

    assert isinstance(error, AccountBannedError)
    assert error.code == "ACCOUNT_BANNED"
    assert error.details == {"status_reason": localized_status_reason(None)}
    assert error.presentation is ErrorPresentation.FULL_SCREEN
    assert error.log_context["defect"] == "restricted_scope_without_restricted_status"


def test_reject_restricted_session_returns_an_unrestricted_principal() -> None:
    principal = _principal()

    assert reject_restricted_session(principal) is principal


@pytest.mark.parametrize(
    ("kind", "error_type"),
    [
        (RestrictionKind.SUSPENDED, AccountSuspendedError),
        (RestrictionKind.BANNED, AccountBannedError),
        (None, AccountBannedError),
    ],
)
def test_reject_restricted_session_raises_the_account_error(
    kind: RestrictionKind | None,
    error_type: type[Exception],
) -> None:
    with pytest.raises(error_type):
        reject_restricted_session(
            _principal(SessionRestriction(kind), SessionScope.ACCOUNT_RESTRICTED)
        )


# --- dependencies ----------------------------------------------------------------------------


def test_gate_dependency_rejects_and_opt_in_dependency_returns_a_restricted_principal() -> None:
    restricted = _principal(SessionRestriction(RestrictionKind.SUSPENDED))

    async def authenticate() -> CurrentPrincipal:
        return restricted

    gate = restricted_session_gate(authenticate)
    allowed = restricted_session_allowed(authenticate)

    with pytest.raises(AccountSuspendedError):
        asyncio.run(gate(principal=restricted))
    assert asyncio.run(allowed(principal=restricted)) is restricted


# --- route-vs-contract agreement ---------------------------------------------------------------


def _contract(*operations: tuple[str, str, bool | None]) -> dict[str, Any]:
    paths: dict[str, dict[str, Any]] = {}
    for method, path, allowed in operations:
        operation: dict[str, Any] = {"operationId": f"{method}_{path}"}
        if allowed is not None:
            operation["x-allow-restricted-session"] = allowed
        paths.setdefault(path, {})[method] = operation
    return {"openapi": "3.1.0", "paths": paths}


def _synthetic_routes() -> FastAPI:
    async def authenticate() -> CurrentPrincipal:
        return _principal()

    authenticate = session_authenticator(authenticate)
    gated = restricted_session_gate(authenticate)
    allowed = restricted_session_allowed(authenticate)

    async def session_of() -> object:
        return object()

    async def user_id_of(principal: Annotated[CurrentPrincipal, Depends(allowed)]) -> str:
        return str(principal.user_id)

    router = APIRouter(prefix="/widgets")

    @router.get("/me")
    async def widgets_me(principal: Annotated[CurrentPrincipal, Depends(allowed)]) -> dict:
        return {}

    @router.get("/me/nested")
    async def widgets_me_nested(user_id: Annotated[str, Depends(user_id_of)]) -> dict:
        return {}

    @router.get("/{widget_id}")
    async def widgets_get(
        widget_id: str,
        principal: Annotated[CurrentPrincipal, Depends(gated)],
    ) -> dict:
        return {}

    @router.post("/mixed")
    async def widgets_mixed(
        first: Annotated[CurrentPrincipal, Depends(allowed)],
        second: Annotated[CurrentPrincipal, Depends(gated)],
    ) -> dict:
        return {}

    @router.get("/unguarded")
    async def widgets_unguarded(
        principal: Annotated[CurrentPrincipal, Depends(authenticate)],
    ) -> dict:
        return {}

    @router.post("/notes", operation_id="widgets_create_note")
    async def widgets_create_note(
        idempotency: Annotated[
            IdempotentRequest,
            Depends(
                idempotency_dependency(
                    "widgets_create_note",
                    principal_dependency=allowed,
                    session_dependency=session_of,
                )
            ),
        ],
    ) -> dict:
        return {}

    application = FastAPI()
    api = APIRouter(prefix="/v1")
    api.include_router(router)
    application.include_router(api)
    return application


def _synthetic_declarations() -> dict[tuple[str, str], RouteDeclaration]:
    return {
        (declaration.method, declaration.path): declaration
        for declaration in route_declarations(_synthetic_routes().routes)
    }


def test_route_declarations_find_the_opt_in_through_included_routers_and_nested_dependencies() -> (
    None
):
    declarations = _synthetic_declarations()

    assert declarations[("get", "/v1/widgets/me")].allows_restricted_session is True
    assert declarations[("get", "/v1/widgets/me/nested")].allows_restricted_session is True
    assert declarations[("get", "/v1/widgets/{widget_id}")].allows_restricted_session is False
    assert declarations[("get", "/v1/widgets/{widget_id}")].declares_gate is True
    assert declarations[("post", "/v1/widgets/notes")].allows_restricted_session is True
    assert declarations[("get", "/v1/widgets/me")].declares_unguarded_authentication is False
    assert declarations[("get", "/v1/widgets/unguarded")].declares_unguarded_authentication


def test_core_idempotency_opt_in_is_a_restricted_session_declaration() -> None:
    application = FastAPI()

    @application.post("/v1/plain", operation_id="tests_plain")
    async def plain(
        idempotency: Annotated[IdempotentRequest, Depends(idempotent("tests_plain"))],
    ) -> dict:
        return {}

    @application.post("/v1/allowed", operation_id="tests_allowed")
    async def allowed(
        idempotency: Annotated[
            IdempotentRequest,
            Depends(idempotent("tests_allowed", allow_restricted_session=True)),
        ],
    ) -> dict:
        return {}

    declarations = {item.path: item for item in route_declarations(application.routes)}

    assert declarations["/v1/plain"].allows_restricted_session is False
    assert declarations["/v1/plain"].declares_gate is True
    assert declarations["/v1/allowed"].allows_restricted_session is True
    assert declarations["/v1/allowed"].declares_gate is False
    assert not any(item.declares_unguarded_authentication for item in declarations.values())


def test_agreeing_routes_and_contract_have_no_mismatch() -> None:
    contract = _contract(
        ("get", "/v1/widgets/me", True),
        ("get", "/v1/widgets/me/nested", True),
        ("get", "/v1/widgets/{id}", None),
        ("post", "/v1/widgets/notes", True),
        ("get", "/v1/contract-only", True),
    )
    declarations = [
        declaration
        for declaration in _synthetic_declarations().values()
        if declaration.path not in {"/v1/widgets/mixed", "/v1/widgets/unguarded"}
    ]

    assert restricted_session_mismatches(declarations, contract) == []


def test_route_opted_in_without_the_contract_extension_is_a_mismatch() -> None:
    contract = _contract(("get", "/v1/widgets/me", False), ("get", "/v1/widgets/me/nested", None))

    mismatches = restricted_session_mismatches(_synthetic_declarations().values(), contract)

    assert any(m.startswith("GET /v1/widgets/me declares") for m in mismatches)
    assert any(m.startswith("GET /v1/widgets/me/nested declares") for m in mismatches)


def test_contract_extension_without_the_route_opt_in_is_a_mismatch() -> None:
    contract = _contract(("get", "/v1/widgets/{widget_ref}", True))

    mismatches = restricted_session_mismatches(_synthetic_declarations().values(), contract)

    assert [m for m in mismatches if "widget_id" in m] == [
        "GET /v1/widgets/{widget_id} has x-allow-restricted-session: true in the contract, "
        "the route does not declare RestrictedSessionAllowed"
    ]


def _contract_of_every_synthetic_opt_in() -> dict[str, Any]:
    return _contract(
        ("get", "/v1/widgets/me", True),
        ("get", "/v1/widgets/me/nested", True),
        ("post", "/v1/widgets/notes", True),
        ("post", "/v1/widgets/mixed", True),
    )


def test_route_with_the_opt_in_and_a_default_dependency_is_a_mismatch() -> None:
    mismatches = restricted_session_mismatches(
        _synthetic_declarations().values(), _contract_of_every_synthetic_opt_in()
    )

    assert (
        "POST /v1/widgets/mixed declares RestrictedSessionAllowed and a default user dependency"
    ) in mismatches


def test_route_declaring_the_token_validation_directly_is_a_mismatch() -> None:
    mismatches = restricted_session_mismatches(
        _synthetic_declarations().values(), _contract_of_every_synthetic_opt_in()
    )

    assert sorted(mismatches) == [
        "GET /v1/widgets/unguarded declares the access token validation directly, outside the "
        "default user dependency and RestrictedSessionAllowed",
        "POST /v1/widgets/mixed declares RestrictedSessionAllowed and a default user dependency",
    ]


def test_opted_in_route_missing_from_the_contract_is_a_mismatch() -> None:
    contract = _contract_of_every_synthetic_opt_in()
    del contract["paths"]["/v1/widgets/notes"]

    mismatches = restricted_session_mismatches(_synthetic_declarations().values(), contract)

    assert (
        "POST /v1/widgets/notes declares RestrictedSessionAllowed, the contract has no such "
        "operation"
    ) in mismatches


def test_contract_extension_must_be_literally_true() -> None:
    contract = _contract(("get", "/v1/a", True), ("get", "/v1/b", False), ("get", "/v1/c", None))
    contract["paths"]["/v1/d"] = {"get": {"x-allow-restricted-session": "true"}}

    assert contract_allowances(contract) == {
        ("get", "/v1/a"): True,
        ("get", "/v1/b"): False,
        ("get", "/v1/c"): False,
        ("get", "/v1/d"): False,
    }


def test_application_routes_agree_with_the_contract() -> None:
    declarations = route_declarations(create_app().routes)

    assert declarations
    assert restricted_session_mismatches(declarations, load_contract()) == []


def test_exactly_the_marked_routes_are_opted_in() -> None:
    declarations = route_declarations(create_app().routes)

    opted_in = {
        (declaration.method, declaration.path)
        for declaration in declarations
        if declaration.allows_restricted_session
    }
    assert opted_in == OPTED_IN_ROUTES


@pytest.mark.parametrize(("method", "path"), sorted(OPTED_IN_ROUTES))
def test_flipping_an_opted_in_route_in_the_contract_fails_the_agreement(
    method: str,
    path: str,
) -> None:
    contract = copy.deepcopy(load_contract())
    contract_path = next(
        candidate
        for candidate in contract["paths"]
        if path_template(candidate) == path_template(path)
    )
    contract["paths"][contract_path][method]["x-allow-restricted-session"] = False

    mismatches = restricted_session_mismatches(route_declarations(create_app().routes), contract)

    assert mismatches == [
        f"{method.upper()} {path} declares RestrictedSessionAllowed, the contract operation "
        "has no x-allow-restricted-session: true"
    ]


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        (
            "get",
            "/v1/users/me",
            "GET /v1/users/me has x-allow-restricted-session: true in the contract, the route "
            "does not declare RestrictedSessionAllowed",
        ),
        (
            "get",
            "/v1/users/me/profile",
            "GET /v1/users/me/profile declares RestrictedSessionAllowed, the contract operation "
            "has no x-allow-restricted-session: true",
        ),
    ],
)
def test_flipping_a_template_route_declaration_fails_the_agreement(
    method: str,
    path: str,
    expected: str,
) -> None:
    declarations = route_declarations(create_app().routes)
    assert (method, path) in {(item.method, item.path) for item in declarations}
    flipped = [
        replace(
            declaration,
            allows_restricted_session=not declaration.allows_restricted_session,
            declares_gate=not declaration.declares_gate,
        )
        if (declaration.method, declaration.path) == (method, path)
        else declaration
        for declaration in declarations
    ]

    assert restricted_session_mismatches(flipped, load_contract()) == [expected]
