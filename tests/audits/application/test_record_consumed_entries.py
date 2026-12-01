import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.accounts import AccountSummary
from app.common.contracts.audit import AuditAccessInput, AuditActionInput
from app.modules.audits.application.dto import (
    StaffLocked,
    StaffSignedIn,
    SystemModerationAction,
)
from app.modules.audits.application.use_cases.record_staff_lockout import (
    RecordStaffLockoutUseCase,
)
from app.modules.audits.application.use_cases.record_staff_sign_in import (
    RecordStaffSignInUseCase,
)
from app.modules.audits.application.use_cases.record_system_moderation_action import (
    RecordSystemModerationActionUseCase,
)
from app.modules.audits.domain.exceptions import StaffRoleUnavailableError

NOW = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
SESSION: Any = object()


class FakeAudit:
    def __init__(self) -> None:
        self.actions: list[tuple[object, AuditActionInput]] = []

    async def record_action(self, session: Any, entry: AuditActionInput) -> UUID:
        self.actions.append((session, entry))
        return uuid4()

    async def record_access(self, session: Any, entry: AuditAccessInput) -> UUID:
        raise AssertionError("consumed events write no access entry")


class FakeAccounts:
    def __init__(self, role: str | None) -> None:
        self.role = role

    async def get_account_summary(self, user_id: UUID) -> AccountSummary | None:
        if self.role is None:
            return None
        return SimpleNamespace(user_id=user_id, role=self.role)  # type: ignore[return-value]


def _signed_in(is_emergency: bool = False) -> StaffSignedIn:
    return StaffSignedIn(uuid4(), uuid4(), uuid4(), is_emergency, NOW)


def test_a_sign_in_names_the_staff_actor_with_the_role_read_now() -> None:
    audit = FakeAudit()
    event = _signed_in(is_emergency=True)

    asyncio.run(
        RecordStaffSignInUseCase(audit, FakeAccounts("moderator")).execute(SESSION, event)  # type: ignore[arg-type]
    )

    [(session, entry)] = audit.actions
    assert session is SESSION
    assert entry.actor.actor_kind == "staff"
    assert (entry.actor.actor_id, entry.actor.actor_role) == (event.user_id, "moderator")
    assert (entry.actor.session_id, entry.actor.is_emergency) == (event.session_id, True)
    assert (entry.action, entry.module) == ("auth.staff.signed_in", "auth")
    assert (entry.object_type, entry.object_id) == ("staff_session", event.session_id)
    assert entry.details == {"outbox_id": event.outbox_id, "signed_in_at": NOW}


@pytest.mark.parametrize("role", [None, "user"])
def test_a_sign_in_of_an_account_that_is_no_longer_staff_writes_nothing(role: str | None) -> None:
    audit = FakeAudit()

    with pytest.raises(StaffRoleUnavailableError) as raised:
        asyncio.run(
            RecordStaffSignInUseCase(audit, FakeAccounts(role)).execute(SESSION, _signed_in())  # type: ignore[arg-type]
        )

    assert raised.value.code == "AUDIT_WRITE_FAILED"
    assert audit.actions == []


def test_a_lockout_is_an_entry_of_the_system_about_the_staff_account() -> None:
    audit = FakeAudit()
    event = StaffLocked(uuid4(), uuid4(), NOW, NOW)

    asyncio.run(RecordStaffLockoutUseCase(audit).execute(SESSION, event))  # type: ignore[arg-type]

    [(_, entry)] = audit.actions
    assert entry.actor.actor_kind == "system"
    assert (entry.actor.actor_id, entry.actor.actor_role, entry.actor.is_emergency) == (
        None,
        None,
        False,
    )
    assert (entry.action, entry.module) == ("auth.staff.locked", "auth")
    assert (entry.object_type, entry.object_id) == ("staff_account", event.user_id)
    assert entry.details["locked_until"] == NOW


def test_a_system_moderation_action_keeps_case_rule_and_target() -> None:
    audit = FakeAudit()
    event = SystemModerationAction(
        uuid4(), uuid4(), uuid4(), "hide_content", "message", uuid4(), "P19", "S2", NOW
    )

    asyncio.run(RecordSystemModerationActionUseCase(audit).execute(SESSION, event))  # type: ignore[arg-type]

    [(_, entry)] = audit.actions
    assert entry.actor.actor_kind == "system"
    assert (entry.action, entry.module) == ("reports.moderation_action.applied", "reports")
    assert (entry.object_type, entry.object_id) == ("moderation_action", event.action_id)
    assert (entry.case_id, entry.rule_code) == (event.case_id, "P19")
    assert entry.details == {
        "outbox_id": event.outbox_id,
        "action_type": "hide_content",
        "target_type": "message",
        "target_id": event.target_id,
        "severity": "S2",
        "applied_at": NOW,
    }
