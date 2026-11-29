import asyncio
import logging
from typing import Any
from uuid import uuid4

import pytest

from app.common.contracts.audit import AuditAccessInput, AuditActionInput, AuditActor
from app.modules.users.infrastructure.integrations.logging_audit_recorder import (
    LoggingAuditRecorder,
)

_ACTOR = AuditActor(
    actor_kind="staff",
    actor_id=uuid4(),
    actor_role="moderator",
    session_id=uuid4(),
    is_emergency=False,
)
_PERSONAL = "+77011234567"


def test_an_action_is_logged_with_actor_object_and_reason_and_gets_an_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    object_id = uuid4()
    entry = AuditActionInput(
        actor=_ACTOR,
        action="users.commercial_badge.set",
        module="users",
        object_type="user",
        object_id=object_id,
        reason="repeated paid events",
        details={"phone": _PERSONAL},
    )

    with caplog.at_level(logging.INFO):
        entry_id = asyncio.run(LoggingAuditRecorder().record_action(_session(), entry))

    text = caplog.text
    assert f"entry_id={entry_id}" in text
    assert "action=users.commercial_badge.set" in text
    assert f"actor_id={_ACTOR.actor_id}" in text
    assert "actor_role=moderator" in text
    assert "module=users" in text
    assert f"object_id={object_id}" in text
    assert "repeated paid events" in text
    assert _PERSONAL not in text


def test_an_access_is_logged_without_details(caplog: pytest.LogCaptureFixture) -> None:
    entry = AuditAccessInput(
        actor=_ACTOR,
        access_kind="phone_search",
        object_type="user",
        object_id=None,
        reason="complaint",
        details={"masked_phone": _PERSONAL},
    )

    with caplog.at_level(logging.INFO):
        entry_id = asyncio.run(LoggingAuditRecorder().record_access(_session(), entry))

    assert f"entry_id={entry_id}" in caplog.text
    assert "access_kind=phone_search" in caplog.text
    assert _PERSONAL not in caplog.text


def test_each_entry_gets_a_new_id() -> None:
    service = LoggingAuditRecorder()
    entry = AuditActionInput(
        actor=_ACTOR, action="users.x.y", module="users", object_type="user", object_id=None
    )

    first = asyncio.run(service.record_action(_session(), entry))
    second = asyncio.run(service.record_action(_session(), entry))

    assert first != second


def _session() -> Any:
    return None
