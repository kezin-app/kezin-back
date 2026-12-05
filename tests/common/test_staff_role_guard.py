"""The staff role guard and the enumeration of every `/v1/admin` route (CAP-4, BRQ-13 R11, AC8)."""

import asyncio
from typing import Annotated, Any
from uuid import uuid4

import pytest
from fastapi import APIRouter, Depends, FastAPI

from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.authorization.staff_guard import (
    staff_authenticator,
    staff_role_guard,
)
from app.common.exceptions.base import ForbiddenError
from app.main import create_app
from tests.staff_routes import (
    PUBLIC_ADMIN_OPERATIONS,
    StaffRouteDeclaration,
    contract_staff_roles,
    staff_role_mismatches,
    staff_route_declarations,
    unserved_public_operations,
)
from tool.contracts.contract_check import load_contract

ALL = tuple(StaffRole)


def _principal(role: StaffRole) -> StaffPrincipal:
    return StaffPrincipal(uuid4(), uuid4(), role, 1)


@staff_authenticator
async def _authenticate() -> StaffPrincipal:
    return _principal(StaffRole.SUPPORT)


# --- the guard ---------------------------------------------------------------------------------


@pytest.mark.parametrize("role", list(StaffRole))
def test_a_listed_role_passes_and_any_other_is_forbidden(role: StaffRole) -> None:
    guard = staff_role_guard(_authenticate, (StaffRole.SUPER_ADMIN, StaffRole.MODERATOR))
    principal = _principal(role)

    if role in (StaffRole.SUPER_ADMIN, StaffRole.MODERATOR):
        assert asyncio.run(guard(principal=principal)) is principal
    else:
        with pytest.raises(ForbiddenError):
            asyncio.run(guard(principal=principal))


def test_a_guard_without_roles_is_refused_at_build_time() -> None:
    with pytest.raises(ValueError):
        staff_role_guard(_authenticate, ())


def _app() -> FastAPI:
    guarded = staff_role_guard(_authenticate, (StaffRole.ADMIN, StaffRole.SUPER_ADMIN))
    broad = staff_role_guard(_authenticate, ALL)
    router = APIRouter(prefix="/admin")

    @router.get("/guarded")
    async def guarded_route(principal: Annotated[StaffPrincipal, Depends(guarded)]) -> dict:
        return {}

    @router.get("/nested")
    async def nested_route(
        first: Annotated[StaffPrincipal, Depends(broad)],
        second: Annotated[StaffPrincipal, Depends(guarded)],
    ) -> dict:
        return {}

    @router.get("/bare")
    async def bare_route() -> dict:
        return {}

    @router.get("/unguarded")
    async def unguarded_route(
        principal: Annotated[StaffPrincipal, Depends(_authenticate)],
    ) -> dict:
        return {}

    @router.get("/outside")
    async def outside_route() -> dict:
        return {}

    application = FastAPI()
    api = APIRouter(prefix="/v1")
    api.include_router(router)
    application.include_router(api)
    application.get("/health")(lambda: {})
    return application


def _declarations() -> dict[tuple[str, str], StaffRouteDeclaration]:
    # The synthetic routes live under /v1/admin: rebuild the paths with the real prefix.
    return {(item.method, item.path): item for item in staff_route_declarations(_app().routes)}


def test_declarations_find_guards_through_included_routers_and_several_dependencies() -> None:
    declarations = _declarations()

    assert declarations[("get", "/v1/admin/guarded")].effective_roles == {
        StaffRole.ADMIN,
        StaffRole.SUPER_ADMIN,
    }
    assert declarations[("get", "/v1/admin/nested")].effective_roles == {
        StaffRole.ADMIN,
        StaffRole.SUPER_ADMIN,
    }
    assert declarations[("get", "/v1/admin/bare")].role_lists == ()
    assert ("get", "/health") not in declarations
    assert declarations[("get", "/v1/admin/unguarded")].declares_unguarded_authentication
    assert not declarations[("get", "/v1/admin/guarded")].declares_unguarded_authentication


def _contract(roles: dict[str, str], *, public: tuple[str, ...] = ()) -> dict[str, Any]:
    paths: dict[str, Any] = {}
    for name, line in roles.items():
        paths[f"/v1/admin/{name}"] = {
            "get": {
                "description": f"Does a thing.\n{line}",
                "security": [{"StaffBearer": []}],
            }
        }
    for name in public:
        paths[f"/v1/admin/{name}"] = {"get": {"description": "Roles: nobody.", "security": []}}
    return {"openapi": "3.1.0", "paths": paths}


def test_a_route_without_a_role_list_fails_the_enumeration() -> None:
    declarations = list(_declarations().values())
    contract = _contract({"guarded": "Roles: super_admin, admin."})

    mismatches = staff_role_mismatches(declarations, contract, frozenset())

    assert any("GET /v1/admin/bare has no role list" in item for item in mismatches)
    assert any("GET /v1/admin/outside has no role list" in item for item in mismatches)
    assert any("GET /v1/admin/unguarded" in item and "directly" in item for item in mismatches)
    assert not any("GET /v1/admin/guarded " in item for item in mismatches)


@pytest.mark.parametrize(
    "line", ["Roles: super_admin.", "Roles: super_admin, admin, support.", "Roles: admin."]
)
def test_roles_that_differ_from_the_contract_fail(line: str) -> None:
    declarations = [_declarations()[("get", "/v1/admin/guarded")]]

    mismatches = staff_role_mismatches(declarations, _contract({"guarded": line}), frozenset())

    assert len(mismatches) == 1 and "the contract lists" in mismatches[0]


def test_the_contract_roles_line_ignores_notes_and_the_public_operations_are_unsecured() -> None:
    contract = _contract(
        {"a": "Roles: super_admin, admin, support (read-only).", "b": "Roles: super_admin."},
        public=("open",),
    )

    roles = contract_staff_roles(contract)

    assert roles[("get", "/v1/admin/a")] == {"super_admin", "admin", "support"}
    assert roles[("get", "/v1/admin/b")] == {"super_admin"}
    assert roles[("get", "/v1/admin/open")] is None


def test_a_public_operation_must_not_declare_a_guard_nor_be_secured_by_the_contract() -> None:
    declarations = [_declarations()[("get", "/v1/admin/guarded")]]
    public = frozenset({("get", "/v1/admin/guarded")})

    mismatches = staff_role_mismatches(
        declarations, _contract({"guarded": "Roles: admin."}), public
    )

    assert any("public and declares a role list" in item for item in mismatches)
    assert any("contract secures it" in item for item in mismatches)


def test_a_new_unsecured_contract_operation_must_be_listed_as_public() -> None:
    declarations = list(_declarations().values())

    problems = unserved_public_operations(
        _contract({}, public=("bare",)), declarations, frozenset()
    )

    assert len(problems) == 1 and "/v1/admin/bare" in problems[0]


# --- the served application ----------------------------------------------------------------------


def test_every_served_admin_route_names_the_roles_of_its_contract_operation() -> None:
    declarations = staff_route_declarations(create_app().routes)
    contract = load_contract()

    assert declarations, "no /v1/admin route is served"
    assert staff_role_mismatches(declarations, contract) == []
    assert unserved_public_operations(contract, declarations) == []


def test_exactly_the_three_auth_operations_are_public_and_the_rest_name_roles() -> None:
    declarations = staff_route_declarations(create_app().routes)

    public = {(item.method, item.path) for item in declarations if not item.role_lists}

    assert public == PUBLIC_ADMIN_OPERATIONS
    guarded = {(item.method, item.path): item.effective_roles for item in declarations}
    for operation in (
        ("post", "/v1/admin/auth/sign-out"),
        ("get", "/v1/admin/auth/me"),
    ):
        assert guarded[operation] == set(StaffRole)


def test_the_enumeration_sees_a_guardless_route_added_to_the_served_application() -> None:
    application = create_app()

    @application.get("/v1/admin/forgotten")
    async def forgotten() -> dict:
        return {}

    mismatches = staff_role_mismatches(
        staff_route_declarations(application.routes), load_contract()
    )

    assert mismatches == ["GET /v1/admin/forgotten has no role list (require_staff_roles)"]


# --- incidents (story 23-8; BRQ-13 R6, S5; Q-INCIDENTS-3) ----------------------------------------

INCIDENTS_READS = frozenset(
    {
        ("get", "/v1/admin/incidents"),
        ("get", "/v1/admin/incidents/{incident_id}"),
        ("get", "/v1/admin/incidents/{incident_id}/authority-notice"),
    }
)
# Every incidents write and the audit action it records in its own transaction. Each action is
# asserted on the stored audit row by the module's API integration tests
# (tests/incidents/integration/test_admin_incident*_api_integration.py).
INCIDENTS_AUDITED_WRITES = {
    ("post", "/v1/admin/incidents"): "incidents.incident.create",
    ("post", "/v1/admin/incidents/{incident_id}/steps"): "incidents.incident.record_step",
    ("post", "/v1/admin/incidents/{incident_id}/user-notices"): "incidents.incident.notify_users",
    ("post", "/v1/admin/incidents/{incident_id}/close"): "incidents.incident.close",
}


def test_the_incidents_routes_are_for_super_admin_and_admin_and_every_write_is_audited() -> None:
    declarations = {
        (item.method, item.path): item
        for item in staff_route_declarations(create_app().routes)
        if item.path.startswith("/v1/admin/incidents")
    }

    assert set(declarations) == INCIDENTS_READS | set(INCIDENTS_AUDITED_WRITES)
    for declaration in declarations.values():
        assert declaration.effective_roles == {StaffRole.SUPER_ADMIN, StaffRole.ADMIN}, (
            declaration.describe()
        )
    writes = {operation for operation in declarations if operation[0] != "get"}
    assert writes == set(INCIDENTS_AUDITED_WRITES)
