"""Route-vs-contract agreement for the staff role guard (BRQ-13 R11, AC8; story 13-4).

Every served `/v1/admin` route must name its roles with `require_staff_roles`, and the roles must
equal the `Roles:` line of its contract description. The only operations without a guard are the
ones whose contract security is not `StaffBearer`: sign-in, password setup and refresh.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from fastapi.routing import APIRoute, iter_route_contexts
from starlette.routing import BaseRoute

from app.common.authorization.enums import StaffRole
from app.common.authorization.staff_guard import (
    declared_staff_role_lists,
    declares_unguarded_staff_authentication,
)
from tool.contracts.contract_check import HTTP_METHODS, path_template

ADMIN_PREFIX = "/v1/admin"
STAFF_BEARER = "StaffBearer"
PUBLIC_ADMIN_OPERATIONS = frozenset(
    {
        ("post", "/v1/admin/auth/sign-in"),
        ("post", "/v1/admin/auth/password-setup"),
        ("post", "/v1/admin/auth/refresh"),
    }
)
_ROLES_LINE = re.compile(r"^Roles?:(?P<roles>.*)$", re.MULTILINE)
_ROLE_NAMES = frozenset(role.value for role in StaffRole)


@dataclass(frozen=True)
class StaffRouteDeclaration:
    method: str
    path: str
    role_lists: tuple[frozenset[StaffRole], ...]
    declares_unguarded_authentication: bool

    def describe(self) -> str:
        return f"{self.method.upper()} {self.path}"

    @property
    def effective_roles(self) -> frozenset[StaffRole]:
        """The roles that pass every guard of the route."""
        roles = frozenset(StaffRole)
        for role_list in self.role_lists:
            roles &= role_list
        return roles


def staff_route_declarations(routes: Sequence[BaseRoute]) -> list[StaffRouteDeclaration]:
    """Every served HTTP operation under `/v1/admin` with the role lists it declares."""
    declarations: list[StaffRouteDeclaration] = []
    for route in iter_route_contexts(routes):
        path = str(route.path)
        if not isinstance(route.original_route, APIRoute) or not (
            path == ADMIN_PREFIX or path.startswith(f"{ADMIN_PREFIX}/")
        ):
            continue
        for method in route.methods or ():
            declarations.append(
                StaffRouteDeclaration(
                    method=method.lower(),
                    path=path,
                    role_lists=tuple(declared_staff_role_lists(route.dependant)),
                    declares_unguarded_authentication=declares_unguarded_staff_authentication(
                        route.dependant
                    ),
                )
            )
    return sorted(declarations, key=lambda declaration: (declaration.path, declaration.method))


def contract_staff_roles(
    contract: Mapping[str, Any],
) -> dict[tuple[str, str], frozenset[str] | None]:
    """(method, path template) → the roles of the operation's `Roles:` line, or None when the
    operation is not secured by `StaffBearer`. Only operations under `/v1/admin`."""
    roles: dict[tuple[str, str], frozenset[str] | None] = {}
    for path, path_item in (contract.get("paths") or {}).items():
        if not (path == ADMIN_PREFIX or path.startswith(f"{ADMIN_PREFIX}/")):
            continue
        for method, operation in path_item.items():
            if method not in HTTP_METHODS or not isinstance(operation, Mapping):
                continue
            secured = any(
                STAFF_BEARER in requirement for requirement in operation.get("security") or []
            )
            line = _ROLES_LINE.search(str(operation.get("description") or ""))
            listed = (
                frozenset(
                    name
                    for name in re.findall(r"[a-z_]+", line.group("roles").split("(")[0])
                    if name in _ROLE_NAMES
                )
                if line
                else frozenset()
            )
            roles[(method, path_template(path))] = listed if secured else None
    return roles


def staff_role_mismatches(
    declarations: Iterable[StaffRouteDeclaration],
    contract: Mapping[str, Any],
    public_operations: frozenset[tuple[str, str]] = PUBLIC_ADMIN_OPERATIONS,
) -> list[str]:
    """Disagreements between the served `/v1/admin` routes and the contract's role lists.

    Fails closed: a route without a role list is a mismatch whether or not the contract has the
    operation, and a contract `StaffBearer` operation without a roles line cannot be compared.
    """
    contract_roles = contract_staff_roles(contract)
    mismatches: list[str] = []
    for declaration in declarations:
        key = (declaration.method, path_template(declaration.path))
        if declaration.declares_unguarded_authentication:
            mismatches.append(
                f"{declaration.describe()} declares the staff token validation directly, "
                "outside require_staff_roles"
            )
        if key in public_operations:
            if declaration.role_lists:
                mismatches.append(f"{declaration.describe()} is public and declares a role list")
            if key in contract_roles and contract_roles[key] is not None:
                mismatches.append(f"{declaration.describe()} is public but the contract secures it")
            continue
        if not declaration.role_lists:
            mismatches.append(f"{declaration.describe()} has no role list (require_staff_roles)")
            continue
        if key not in contract_roles:
            continue
        expected = contract_roles[key]
        if expected is None:
            mismatches.append(
                f"{declaration.describe()} declares roles, the contract operation is not StaffBearer"
            )
        elif not expected:
            mismatches.append(f"{declaration.describe()}: the contract lists no roles")
        elif {role.value for role in declaration.effective_roles} != expected:
            mismatches.append(
                f"{declaration.describe()} allows "
                f"{sorted(role.value for role in declaration.effective_roles)}, the contract lists "
                f"{sorted(expected)}"
            )
    return mismatches


def unserved_public_operations(
    contract: Mapping[str, Any],
    declarations: Iterable[StaffRouteDeclaration],
    public_operations: frozenset[tuple[str, str]] = PUBLIC_ADMIN_OPERATIONS,
) -> list[str]:
    """Contract operations under `/v1/admin` that are not `StaffBearer` but are missing from the
    public list: a new unguarded operation must be added to the list on purpose."""
    served = {(item.method, path_template(item.path)) for item in declarations}
    return [
        f"{method.upper()} {path} is not secured by StaffBearer in the contract and is not a known "
        "public admin operation"
        for (method, path), roles in contract_staff_roles(contract).items()
        if roles is None and (method, path) not in public_operations and (method, path) in served
    ]
