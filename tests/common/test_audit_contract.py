import dataclasses
import inspect
from collections.abc import Mapping
from typing import Any, get_args, get_type_hints
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import StaffRole
from app.common.contracts.audit import (
    AuditAccessInput,
    AuditActionInput,
    AuditActor,
    AuditService,
)

ACCESS_KINDS = (
    "profile_view",
    "case_view",
    "event_view",
    "blocks_view",
    "invitation_file_view",
    "phone_search",
    "data_export",
    "deletion",
    "csv_export",
    "access_log_view",
)


def _staff() -> AuditActor:
    return AuditActor(
        actor_kind="staff",
        actor_id=uuid4(),
        actor_role="moderator",
        session_id=uuid4(),
        is_emergency=False,
    )


def test_actor_fields_follow_the_port_registry() -> None:
    assert [field.name for field in dataclasses.fields(AuditActor)] == [
        "actor_kind",
        "actor_id",
        "actor_role",
        "session_id",
        "is_emergency",
    ]
    hints = get_type_hints(AuditActor)
    assert hints["actor_role"] == StaffRole | None
    assert hints["actor_id"] == UUID | None


def test_action_input_defaults_and_fields_follow_the_port_registry() -> None:
    entry = AuditActionInput(
        actor=_staff(),
        action="users.user.suspend",
        module="users",
        object_type="user",
        object_id=uuid4(),
    )

    assert [field.name for field in dataclasses.fields(AuditActionInput)] == [
        "actor",
        "action",
        "module",
        "object_type",
        "object_id",
        "case_id",
        "rule_code",
        "reason",
        "evidence_ref",
        "authority_order_ref",
        "details",
    ]
    assert entry.case_id is None
    assert entry.rule_code is None
    assert entry.reason is None
    assert entry.evidence_ref is None
    assert entry.authority_order_ref is None
    assert entry.details == {}
    assert get_type_hints(AuditActionInput)["details"] == Mapping[str, Any]


def test_action_inputs_do_not_share_one_details_mapping() -> None:
    first = AuditActionInput(
        actor=_staff(), action="a.b.c", module="a", object_type="b", object_id=None
    )
    second = AuditActionInput(
        actor=_staff(), action="a.b.c", module="a", object_type="b", object_id=None
    )

    assert first.details is not second.details


def test_access_input_lists_the_ten_access_kinds_in_registry_order() -> None:
    kinds = get_args(get_type_hints(AuditAccessInput)["access_kind"])

    assert kinds == ACCESS_KINDS
    entry = AuditAccessInput(
        actor=_staff(),
        access_kind="profile_view",
        object_type="user",
        object_id=None,
        reason=None,
    )
    assert entry.case_id is None
    assert entry.details == {}


@pytest.mark.parametrize("value_type", [AuditActor, AuditActionInput, AuditAccessInput])
def test_value_types_are_frozen(value_type: type) -> None:
    assert value_type.__dataclass_params__.frozen  # type: ignore[attr-defined]


def test_service_declares_the_two_writing_methods_of_the_port_registry() -> None:
    for name, entry_type in (
        ("record_action", AuditActionInput),
        ("record_access", AuditAccessInput),
    ):
        method = getattr(AuditService, name)
        assert inspect.iscoroutinefunction(method)
        hints = get_type_hints(method)
        assert list(inspect.signature(method).parameters) == ["self", "session", "entry"]
        assert hints["session"] is AsyncSession
        assert hints["entry"] is entry_type
        assert hints["return"] is UUID
