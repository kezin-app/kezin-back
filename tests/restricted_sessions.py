"""Route-vs-contract agreement for the restricted-session gate (AD-18, CAP-9)."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from fastapi.routing import APIRoute, iter_route_contexts
from starlette.routing import BaseRoute

from app.common.authorization.restricted_session import (
    declares_restricted_session_allowed,
    declares_restricted_session_gate,
    declares_unguarded_authentication,
)
from tool.contracts.contract_check import HTTP_METHODS, path_template

ALLOW_RESTRICTED_SESSION_EXTENSION = "x-allow-restricted-session"


@dataclass(frozen=True, order=True)
class RouteDeclaration:
    method: str
    path: str
    allows_restricted_session: bool
    declares_gate: bool
    declares_unguarded_authentication: bool = False

    def describe(self) -> str:
        return f"{self.method.upper()} {self.path}"


def route_declarations(routes: Sequence[BaseRoute]) -> list[RouteDeclaration]:
    """Every served HTTP operation with its restricted-session declaration."""
    declarations: list[RouteDeclaration] = []
    for route in iter_route_contexts(routes):
        if not isinstance(route.original_route, APIRoute):
            continue
        dependant = route.dependant
        for method in route.methods or ():
            declarations.append(
                RouteDeclaration(
                    method=method.lower(),
                    path=str(route.path),
                    allows_restricted_session=declares_restricted_session_allowed(dependant),
                    declares_gate=declares_restricted_session_gate(dependant),
                    declares_unguarded_authentication=declares_unguarded_authentication(dependant),
                )
            )
    return sorted(declarations)


def contract_allowances(contract: Mapping[str, Any]) -> dict[tuple[str, str], bool]:
    """(method, path template) → whether the operation allows a restricted session."""
    allowances: dict[tuple[str, str], bool] = {}
    for path, path_item in (contract.get("paths") or {}).items():
        if not isinstance(path_item, Mapping):
            continue
        for method, operation in path_item.items():
            if method in HTTP_METHODS and isinstance(operation, Mapping):
                allowances[(method, path_template(path))] = (
                    operation.get(ALLOW_RESTRICTED_SESSION_EXTENSION) is True
                )
    return allowances


def restricted_session_mismatches(
    declarations: Iterable[RouteDeclaration],
    contract: Mapping[str, Any],
) -> list[str]:
    """Disagreements between served routes and the contract; contract-only operations skip.

    Also reported: a route that declares the opt-in next to a default user dependency (the
    default dependency would still reject the restricted session), a route that declares the
    token validation directly (it bypasses the gate), and an opted-in route the contract lacks.
    """
    allowances = contract_allowances(contract)
    mismatches: list[str] = []
    for declaration in declarations:
        if declaration.declares_unguarded_authentication:
            mismatches.append(
                f"{declaration.describe()} declares the access token validation directly, "
                "outside the default user dependency and RestrictedSessionAllowed"
            )
        if declaration.allows_restricted_session and declaration.declares_gate:
            mismatches.append(
                f"{declaration.describe()} declares RestrictedSessionAllowed and a default "
                "user dependency"
            )
        allowed = allowances.get((declaration.method, path_template(declaration.path)))
        if allowed is None:
            if declaration.allows_restricted_session:
                mismatches.append(
                    f"{declaration.describe()} declares RestrictedSessionAllowed, the contract "
                    "has no such operation"
                )
            continue
        if declaration.allows_restricted_session and not allowed:
            mismatches.append(
                f"{declaration.describe()} declares RestrictedSessionAllowed, the contract "
                f"operation has no {ALLOW_RESTRICTED_SESSION_EXTENSION}: true"
            )
        elif allowed and not declaration.allows_restricted_session:
            mismatches.append(
                f"{declaration.describe()} has {ALLOW_RESTRICTED_SESSION_EXTENSION}: true in the "
                "contract, the route does not declare RestrictedSessionAllowed"
            )
    return mismatches
