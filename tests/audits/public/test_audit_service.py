import asyncio
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

from app.common.contracts.audit import AuditAccessInput, AuditActionInput, AuditActor
from app.core.dependencies import build_event_registry, get_audit_service
from app.modules.audits.public.audit_service import AuditsAuditService
from tests.audits.fakes import FakeAccessRepository, FakeActionRepository, FakeOutbox

NOW = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
ACTOR = AuditActor("staff", uuid4(), "admin", uuid4(), True)


def _service(
    actions: FakeActionRepository, accesses: FakeAccessRepository, outbox: FakeOutbox
) -> AuditsAuditService:
    return AuditsAuditService(
        action_repository_for=lambda _session: actions,
        access_repository_for=lambda _session: accesses,
        outbox_for=lambda _session: outbox,
        request_id=lambda: "req-1",
        clock=lambda: NOW,
    )


def test_record_action_runs_the_use_case_on_the_callers_session() -> None:
    actions, outbox = FakeActionRepository(), FakeOutbox()
    service = _service(actions, FakeAccessRepository(), outbox)
    session: Any = object()

    entry_id = asyncio.run(
        service.record_action(
            session,
            AuditActionInput(
                actor=ACTOR,
                action="users.user.ban",
                module="users",
                object_type="user",
                object_id=None,
            ),
        )
    )

    assert actions.entries[0][0].id == entry_id
    assert actions.entries[0][0].request_id == "req-1"
    assert [event.name for event in outbox.events] == ["audits.emergency_action.recorded"]


def test_record_access_runs_the_use_case_on_the_callers_session() -> None:
    accesses = FakeAccessRepository()
    service = _service(FakeActionRepository(), accesses, FakeOutbox())
    session: Any = object()

    entry_id = asyncio.run(
        service.record_access(
            session,
            AuditAccessInput(
                actor=ACTOR,
                access_kind="data_export",
                object_type="user",
                object_id=None,
                reason=None,
            ),
        )
    )

    assert accesses.entries[0].id == entry_id
    assert accesses.entries[0].purge_after == date(2027, 11, 30)


def test_the_composition_root_binds_the_real_service() -> None:
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(event_registry=build_event_registry()))
    )

    service = get_audit_service(cast(Any, request))

    assert isinstance(service, AuditsAuditService)


def test_an_unstorable_request_id_is_dropped() -> None:
    from app.core import dependencies
    from app.core.logging import reset_request_id, set_request_id

    for value, expected in [("-", None), ("x" * 65, None), ("abc-123", "abc-123"), ("a b", None)]:
        token = set_request_id(value)
        try:
            assert dependencies._current_request_id() == expected
        finally:
            reset_request_id(token)
