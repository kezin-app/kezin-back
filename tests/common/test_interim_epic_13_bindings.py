import inspect
import sys
from collections.abc import Callable
from typing import Any

import pytest

from app.common.contracts.audit import AuditService
from app.common.contracts.staff_alerts import StaffAlertService
from app.core import dependencies

INTERIM_ADAPTER_PACKAGE = "app.modules.users.infrastructure.integrations."
BINDINGS: list[tuple[Callable[[], Any], type, str]] = [
    (dependencies.get_audit_service, AuditService, "audits"),
    (dependencies.get_staff_alert_service, StaffAlertService, "notifications"),
]


@pytest.mark.parametrize(
    ("getter", "port", "owner"), BINDINGS, ids=[port.__name__ for _, port, _ in BINDINGS]
)
def test_port_resolves_to_an_interim_epic_13_adapter(
    getter: Callable[[], Any], port: type, owner: str
) -> None:
    adapter_class = type(getter())
    module_docstring = sys.modules[adapter_class.__module__].__doc__ or ""

    assert adapter_class.__module__.startswith(INTERIM_ADAPTER_PACKAGE)
    assert module_docstring.startswith(
        f"INTERIM (epic 13): stands in for {owner} `{port.__name__}`"
    )
    assert (adapter_class.__doc__ or "").startswith("INTERIM (epic 13):")


@pytest.mark.parametrize(
    ("getter", "port"),
    [(getter, port) for getter, port, _ in BINDINGS],
    ids=[port.__name__ for _, port, _ in BINDINGS],
)
def test_interim_adapter_implements_every_port_method_with_its_signature(
    getter: Callable[[], Any], port: type
) -> None:
    adapter_class = type(getter())
    methods = {
        name: member for name, member in vars(port).items() if inspect.iscoroutinefunction(member)
    }

    assert methods
    for name, member in methods.items():
        implementation = getattr(adapter_class, name)
        assert inspect.iscoroutinefunction(implementation), name
        assert list(inspect.signature(implementation).parameters) == list(
            inspect.signature(member).parameters
        ), name
