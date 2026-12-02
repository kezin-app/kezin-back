"""The admin foundation serves exactly the contract's 24 staff operations, none of them excluded
from the contract check (admin foundation story 13-11; BRQ-13 R6, R11)."""

from collections.abc import Mapping
from typing import Any

from app.main import create_app
from tool.contracts.contract_check import HTTP_METHODS, load_contract, path_template
from tool.contracts.contract_exclusions import EXCLUDED_OPERATIONS, SKIPPED_OPERATIONS

AUTH_PREFIX = "admin_auth_"
USERS_PREFIX = "admin_users_"
ADMIN_AUTH_OPERATIONS = 5
ADMIN_USERS_OPERATIONS = 19


def _operations(document: Mapping[str, Any], prefix: str) -> dict[str, tuple[str, str]]:
    """operationId → (method, path template) of the operations whose id starts with `prefix`."""
    found: dict[str, tuple[str, str]] = {}
    for path, item in (document.get("paths") or {}).items():
        for method, operation in item.items():
            if method not in HTTP_METHODS or not isinstance(operation, Mapping):
                continue
            operation_id = str(operation.get("operationId", ""))
            if operation_id.startswith(prefix):
                found[operation_id] = (method, path_template(path))
    return found


def test_the_contract_has_five_auth_and_nineteen_users_admin_operations() -> None:
    contract = load_contract()

    assert len(_operations(contract, AUTH_PREFIX)) == ADMIN_AUTH_OPERATIONS
    assert len(_operations(contract, USERS_PREFIX)) == ADMIN_USERS_OPERATIONS


def test_the_application_serves_every_one_of_them_at_the_contract_method_and_path() -> None:
    contract = load_contract()
    served = create_app().openapi()

    for prefix in (AUTH_PREFIX, USERS_PREFIX):
        assert _operations(served, prefix) == _operations(contract, prefix)


def test_no_staff_operation_is_excluded_from_the_contract_check() -> None:
    contract = load_contract()
    staff = {
        (method.upper(), path)
        for prefix in (AUTH_PREFIX, USERS_PREFIX)
        for method, path in _operations(contract, prefix).values()
    }

    assert EXCLUDED_OPERATIONS == ()
    assert staff.isdisjoint(SKIPPED_OPERATIONS)
